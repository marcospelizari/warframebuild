"""`wfb build-all`: every gun's and melee weapon's builds, in parallel, into a new release
(PLAN Q28b, C4, G16, G96).

Workers are spawned with `PYTHONHASHSEED=0` and each loads the dataset once. Results are
written as weapons finish (one file each, manifest counts are order-free), so the release
does not depend on the worker count or finishing order. Weapons whose input key matches the
current release's are copied from it instead of searched (G90 U3, `gun_inputs`,
`melee_inputs`); guns and melee have their own calculator version. A weapon whose key
changed only through calculator code goes through the result gate (G108, `triage`,
`optimize.gate`): its stored builds are re-scored and kept, or searched again where a probe
beats them. Every other search climbs first from the weapon's builds in the current release
and in the `seed` releases (G119), so a data change never loses a better stored build; with
`seed` releases, gated weapons are searched that way too.
"""

import itertools
import os
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.gamedata import release as gamedata_release
from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee_builds import MeleeWeaponBuilds
from app.gamedata.release import GUN_ANSWERS, MELEE, MELEE_ANSWERS, MELEE_SEARCH, current
from app.gamedata.store import GameData, load
from app.optimize.melee_builds import modes
from app.optimize.search import MAX_EVALUATIONS
from app.pipeline import melee_inputs, release, search_pool, triage
from app.pipeline.answers import Answer
from app.pipeline.gun_inputs import INPUTS, gun_keys
from app.pipeline.melee_inputs import melee_keys
from app.pipeline.search_pool import Stored


@dataclass(frozen=True)
class Paths:
    gamedata: Path
    reference: Path
    releases: Path
    app: Path  # sources hashed into the calculator version (E10)

    @classmethod
    def project(cls, root: Path) -> "Paths":
        return cls(root / "gamedata", root / "reference", root / "cache/releases", root / "app")


def run(
    paths: Paths,
    workers: int | None = None,
    budget: int = MAX_EVALUATIONS,
    progress: Callable[[str], None] = lambda _: None,
    rivens: bool = False,
    *,
    answer: Answer,
    seed: Sequence[str] = (),
) -> list[str]:
    """`rivens`: also the riven advice beside each Recommended build (G95; slower).
    `answer`: makes each weapon's stored /builds answer (the API's `Answers`). `seed`: ids
    of earlier releases whose builds every search climbs from too (G119)."""
    started = time.monotonic()
    with release.lock(paths.releases):  # fail now, not after the night's work
        data = load(paths.gamedata)
        key = release.Key(
            data.meta.dataset_hash,
            gamedata_release.tree_hash(paths.reference, "*.json"),
            gamedata_release.calculator_version(paths.app),
            budget,
            rivens,
            gamedata_release.calculator_version(paths.app, MELEE_SEARCH),
            gamedata_release.calculator_version(paths.app, GUN_ANSWERS),
            gamedata_release.calculator_version(paths.app, MELEE_ANSWERS),
            gamedata_release.search_version(paths.app),
        )
        keys = gun_keys(data, key.calculator, budget, rivens)
        mkeys = melee_keys(data, key.melee, budget)
        previous = current(paths.releases)
        guns, melee = _triage(previous, data, key, keys, mkeys)
        extra = [_release(paths.releases, r) for r in seed]
        if extra:
            for t in (guns, melee):
                t.searched.update({s: f"seeded from {', '.join(seed)}" for s in t.gated})
                t.gated.clear()
        gated = _stored(previous, guns.gated, melee.gated)
        seeds = _seeds(list(dict.fromkeys(p for p in (previous, *extra) if p)), guns, melee)
        todo = slowest_first(data, sorted([*guns.searched, *melee.searched, *gated]))
        workers = workers or os.cpu_count() or 1
        copied = sorted(guns.copied | melee.copied)
        capped = sum(map(_capped, gated.values()))
        capped += sum(_capped(b) for b in _kept(previous, guns.copied, copied))
        recorded = previous is None or bool(triage.manifest(previous).get("search_version"))
        progress(
            f"build-all: {len(keys)} guns and {len(mkeys)} melee, {len(todo)} to gate or "
            f"search; {triage.start_line(guns, melee, capped, recorded)}; "
            f"{workers} workers, budget {budget}{', riven advice' if rivens else ''}; "
            "one line per gated or searched weapon (the first may take minutes); Ctrl+C stops"
        )
        tally: dict[str, search_pool.Tally] = {}
        outcomes: Counter[str] = Counter()
        report = _Report(len(todo), started, progress, gated, tally, outcomes)
        kept = _kept(previous, guns.copied, copied)
        folder = _publish(
            paths, data, key, (keys, mkeys), todo, kept, workers, budget, report, answer, seeds
        )
    minutes = (time.monotonic() - started) / 60
    gate = ", ".join(f"{n} {o}" for o, n in sorted(outcomes.items()))
    return [
        f"release {key.id}: {len(keys)} guns ({len(guns.searched)} searched, "
        f"{len(guns.gated)} gated, {len(guns.copied)} copied), "
        f"{len(mkeys)} melee ({len(melee.searched)} searched, {len(melee.gated)} gated, "
        f"{len(melee.copied)} copied), budget {budget}, {minutes:.1f} min"
        + (f"; gate: {gate}" if gate else ""),
        f"written to {folder}, now current",
    ]


def _triage(
    previous: Path | None,
    data: GameData,
    key: release.Key,
    keys: dict[str, str],
    mkeys: dict[str, str],
) -> tuple[triage.Triage, triage.Triage]:
    old = triage.manifest(previous)
    # a release made before G108 records no search version: its search counts as unchanged
    same = old.get("search_version", key.search) == key.search
    changed = triage.changed_reason(old, key.dataset, key.reference, key.budget)
    gun_code, melee_code = old.get("calculator_version"), old.get("melee_calculator_version")
    before = gun_keys(data, gun_code, key.budget, key.rivens) if isinstance(gun_code, str) else None
    mbefore = melee_keys(data, melee_code, key.budget) if isinstance(melee_code, str) else None
    guns = triage.triage(previous, keys, before, INPUTS, "builds", same, changed)
    melee = triage.triage(previous, mkeys, mbefore, melee_inputs.INPUTS, MELEE, same, changed)
    return guns, melee


def _stored(previous: Path | None, guns: set[str], melee: set[str]) -> dict[str, Stored]:
    if previous is None:
        return {}
    out: dict[str, Stored] = {s: _read(previous, s) for s in guns}
    return out | {s: _read_melee(previous, s) for s in melee}


def _release(releases: Path, rid: str) -> Path:
    folder = releases / rid
    if not (folder / "manifest.json").is_file():
        raise release.ReleaseError(f"--seed {rid}: no such release in {releases}")
    return folder


def _seeds(
    folders: list[Path], guns: triage.Triage, melee: triage.Triage
) -> dict[str, list[Stored]]:
    """Each searched weapon's builds in `folders` that have it (G119)."""
    out: dict[str, list[Stored]] = {}
    for slugs, folder, read in ((guns, "builds", _read), (melee, MELEE, _read_melee)):
        for s in slugs.searched:
            found = [read(f, s) for f in folders if (f / folder / f"{s}.json").is_file()]
            if found:
                out[s] = found
    return out


def _kept(previous: Path | None, guns: set[str], slugs: list[str]) -> Iterator[Stored]:
    """The copied weapons' builds, read as they are needed."""
    for s in slugs:
        assert previous is not None
        yield _read(previous, s) if s in guns else _read_melee(previous, s)


def _capped(stored: Stored) -> int:
    if isinstance(stored, MeleeWeaponBuilds):
        return sum(b.budget_capped for b in stored.builds)
    return sum(
        b.budget_capped
        for v in stored.variants
        for b in (v.max, v.recommended, *v.factions.values(), v.primer, v.single_target, v.frame)
        if b is not None
    )


def slowest_first(data: GameData, slugs: list[str]) -> list[str]:
    """Weapons with a bonus element (one Recommended search per element) first, then
    Incarnon guns and melee with two modes, then the rest: a long one never runs alone at the
    end of the run."""
    melee = {w.slug: w for w in data.melee}

    def key(slug: str) -> tuple[bool, bool, str]:
        if slug in melee:
            m = melee[slug]
            return (m.bonus_element is None, len(modes(m)) == 1, slug)
        w = data.weapon_by_slug[slug]
        return (w.bonus_element is None, w.unique_name not in data.incarnon_by_id, slug)

    return sorted(slugs, key=key)


def _read(previous: Path, slug: str) -> WeaponBuilds:
    return WeaponBuilds.model_validate_json((previous / "builds" / f"{slug}.json").read_bytes())


def _read_melee(previous: Path, slug: str) -> MeleeWeaponBuilds:
    return MeleeWeaponBuilds.model_validate_json((previous / MELEE / f"{slug}.json").read_bytes())


def _publish(
    paths: Paths,
    data: GameData,
    key: release.Key,
    keys: tuple[dict[str, str], dict[str, str]],  # guns, melee
    todo: list[str],
    kept: Iterator[Stored],
    workers: int,
    budget: int,
    report: "_Report",
    answer: Answer,
    seeds: dict[str, list[Stored]],
) -> Path:
    guns, melee = keys

    def publish(searched: Iterator[Stored]) -> Path:
        builds = itertools.chain(kept, map(report, searched))
        return release.publish(
            paths.releases,
            key,
            paths.gamedata,
            paths.reference,
            builds,
            set(guns),
            inputs=guns,
            melee=set(melee),
            melee_keys=melee,
            answer=answer,
            workers=workers,
        )

    return search_pool.search(
        data,
        paths.gamedata,
        todo,
        workers,
        budget,
        publish,
        rivens=key.rivens,
        gated=report.gated,
        tally=report.tally,
        seeds=seeds,
    )


@dataclass(frozen=True)
class _Report:
    """One progress line per finished weapon; a gated one says what the gate did (G108)."""

    total: int
    started: float
    progress: Callable[[str], None]
    gated: dict[str, Stored]
    tally: dict[str, search_pool.Tally]
    outcomes: Counter[str]
    done: list[int] = field(default_factory=lambda: [0])

    def __call__(self, b: Stored) -> Stored:
        self.done[0] += 1
        minutes = (time.monotonic() - self.started) / 60
        line = f"{self.done[0]}/{self.total} {b.slug}"
        if b.slug in self.gated:
            t = self.tally.get(b.slug, search_pool.Tally())
            outcome = _outcome(self.gated[b.slug], b, t)
            self.outcomes[outcome] += 1
            line += (
                f" gate: {outcome}, {t.kept} kept, {t.searched} searched, "
                f"{t.probes} gate + {t.evaluations} search evaluations"
            )
        self.progress(f"{line} ({minutes:.1f} min)")
        return b


def _outcome(old: Stored, new: Stored, t: search_pool.Tally) -> str:
    if t.searched:
        return "searched again"
    return "unchanged" if new == old else "updated"

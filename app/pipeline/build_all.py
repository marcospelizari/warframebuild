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
(G119), so a data change never loses a better stored build. `improve`: an unchanged or gated
weapon with builds that ended at the budget is searched on instead, each such build from
itself with that budget (never ending below it), its other builds gated (G120). `reseed`:
every gun with stored builds is searched again with no gate, each search seeded with the
gun's stored builds (wiki buildAll_09). A stopped run's finished weapons are reused by
the next run of the same release (G121, `resume`).
"""

import dataclasses
import itertools
import os
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from app.answers.stored_answer import Answers
from app.gamedata import release as gamedata_release
from app.gamedata.release import GUN_ANSWERS, MELEE, MELEE_ANSWERS, MELEE_SEARCH, current
from app.gamedata.store import GameData, load
from app.optimize.melee_builds import modes
from app.optimize.search import MAX_EVALUATIONS
from app.pipeline import flags, melee_inputs, release, resume, search_pool, stored, triage
from app.pipeline.answer_files import Answer
from app.pipeline.gun_inputs import INPUTS, gun_keys
from app.pipeline.melee_inputs import melee_keys
from app.pipeline.search_pool import Stored


@dataclass(frozen=True)
class Paths:
    gamedata: Path
    reference: Path
    releases: Path
    app: Path  # sources hashed into the calculator version (E10)
    img: Path  # pictures the melee answers list (cache/img)

    @classmethod
    def project(cls, root: Path) -> "Paths":
        return cls(
            root / "gamedata",
            root / "reference",
            root / "cache/releases",
            root / "app",
            root / "cache/img",
        )


def run(
    paths: Paths,
    workers: int | None = None,
    budget: int = MAX_EVALUATIONS,
    progress: Callable[[str], None] = lambda _: None,
    rivens: bool = False,
    *,
    improve: int | None = None,
    reseed: bool = False,
    against: Path | None = None,
    accept: bool = False,
    shard: tuple[int, int] | None = None,
    plan: bool = False,
) -> list[str]:
    """`rivens`: also the riven advice beside each Recommended build (G95; slower).
    Each weapon's stored /builds answer is made by `app.answers` (`Answers`). `improve`:
    the budget for searching on capped builds of unchanged weapons (G120). `reseed`: search
    every gun with stored builds again from all of them. Before the new release becomes
    current its builds are checked for weird builds (`flags`) against the current release
    of `against` (a releases folder; default: this run's previous release); a flag stops the
    run (`flags.Flagged`, the next run resumes), unless `accept`. `shard` (i, n): search only
    every n-th weapon from the i-th, keep them for a later run to resume (no release; wiki
    buildAll_10 §6). `plan`: stop before any search and report the count to search."""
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
        if improve and previous is not None:
            stored.to_improve(previous, guns, melee)
            key = dataclasses.replace(key, improved=f"{improve}:{previous.name}")
        if reseed and previous is not None:
            stored.to_reseed(previous, guns)
            key = dataclasses.replace(key, reseeded=previous.name)
        held = guns.gated | guns.improved | guns.reseeded
        gated = stored.builds(previous, held, melee.gated | melee.improved)
        seeds = stored.seeds(previous, guns, melee)
        todo = slowest_first(data, sorted({*guns.searched, *melee.searched, *gated}))
        done = {s: b for s, b in resume.take(paths.releases, key.id, previous).items() if s in todo}
        todo = [s for s in todo if s not in done]
        if plan:
            return [f"release {key.id}: {len(todo)} to gate or search", f"todo={len(todo)}"]
        if shard is not None:
            todo = todo[shard[0] :: shard[1]]
        workers = workers or os.cpu_count() or 1
        copied = sorted(guns.copied | melee.copied)
        capped = sum(stored.capped(b) for b in gated.values())
        capped += sum(stored.capped(b) for b in stored.kept(previous, guns.copied, copied))
        recorded = previous is None or bool(triage.manifest(previous).get("search_version"))
        progress(
            f"build-all: {len(keys)} guns and {len(mkeys)} melee, {len(todo)} to gate or "
            f"search; {triage.start_line(guns, melee, capped, recorded)}; "
            + (f"resumed (finished before the run was stopped): {len(done)}; " if done else "")
            + f"{workers} workers, budget {budget}{', riven advice' if rivens else ''}; "
            "one line per gated or searched weapon (the first may take minutes); Ctrl+C stops"
        )
        tally: dict[str, search_pool.Tally] = {}
        outcomes: Counter[str] = Counter()
        report = _Report(len(todo), started, progress, gated, tally, outcomes, guns.reseeded)
        kept = itertools.chain(stored.kept(previous, guns.copied, copied), done.values())
        baseline = current(against) if against is not None else previous
        accepted: list[flags.Flag] = []
        folder = _publish(
            paths,
            data,
            key,
            (keys, mkeys),
            todo,
            kept,
            workers,
            budget,
            report,
            Answers(paths.img),
            seeds,
            (guns.improved | melee.improved, improve or 0),
            guns.reseeded,
            lambda temp: accepted.extend(flags.of_release(temp, baseline, accept)),
            resume.keep(paths.releases, key.id) if shard else None,
        )
        if shard:
            return [f"shard {shard[0]}/{shard[1]} of release {key.id}: kept in {folder}"]
        resume.clear(paths.releases)
    minutes = (time.monotonic() - started) / 60
    gate = ", ".join(f"{n} {o}" for o, n in sorted(outcomes.items()))
    return [
        f"release {key.id}: {len(keys)} guns ({len(guns.searched)} searched, "
        f"{len(guns.gated)} gated, {_improved(guns, improve)}"
        + (f"{len(guns.reseeded)} reseeded, " if reseed else "")
        + f"{len(guns.copied)} copied), "
        f"{len(mkeys)} melee ({len(melee.searched)} searched, {len(melee.gated)} gated, "
        f"{_improved(melee, improve)}{len(melee.copied)} copied), budget {budget}"
        + (f", improve budget {improve}" if improve else "")
        + f", {minutes:.1f} min"
        + (f"; gate: {gate}" if gate else ""),
        *flags.lines(accepted, baseline),
        f"written to {folder}, now current",
    ]


def _improved(t: triage.Triage, improve: int | None) -> str:
    return f"{len(t.improved)} improved, " if improve else ""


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
    improve: tuple[set[str], int],
    reseed: set[str],
    check: Callable[[Path], None],
    keep: Callable[[Iterator[Stored]], Path] | None,
) -> Path:
    """`keep`: consumes the searched weapons instead of publishing (a shard)."""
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
            check=check,
        )

    return search_pool.search(
        data,
        paths.gamedata,
        todo,
        workers,
        budget,
        publish if keep is None else (lambda searched: keep(map(report, searched))),
        rivens=key.rivens,
        gated=report.gated,
        tally=report.tally,
        seeds=seeds,
        improve=improve,
        reseed=reseed,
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
    reseeded: set[str] = field(default_factory=set)  # searched, not gated
    done: list[int] = field(default_factory=lambda: [0])

    def __call__(self, b: Stored) -> Stored:
        self.done[0] += 1
        minutes = (time.monotonic() - self.started) / 60
        line = f"{self.done[0]}/{self.total} {b.slug}"
        if b.slug in self.reseeded:
            t = self.tally.get(b.slug, search_pool.Tally())
            line += f" reseed: {t.searched} searched, {t.evaluations} evaluations"
        elif b.slug in self.gated:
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

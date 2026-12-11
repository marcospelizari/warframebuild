"""Releases of precomputed builds (PLAN C4, E10).

`cache/releases/<id>/` holds copies of `gamedata/` and `reference/`, `builds/<slug>.json`
(guns), `melee/<slug>.json` (G96), `answers/` (each weapon's finished /builds answer, G101
R6) and `manifest.json`. The id is the cache key: dataset hash, reference hash, the gun and
melee calculator and answer code versions (hash of each entry point's import closure) and
the search budget.
A release is written into a hidden temp folder, validated and swapped in (`staged`), and
only then does the `current` pointer file switch to it; an interrupted run leaves `current`
unchanged. The last `KEEP` releases stay.
"""

import datetime
import hashlib
import shutil
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee.builds import MeleeWeaponBuilds
from app.gamedata.release import MELEE, POINTER, PRIMERS, AnswerKind, Release, current
from app.gamedata.store import load
from app.optimize.scoring.primer import good_primers
from app.pipeline import answer_files, melee_inputs, staged, update_entries
from app.pipeline.gun_inputs import INPUTS, PARTS, Parts
from app.pipeline.publish import dump

KEEP = 2

# beside the releases, not in one (seconds vary, releases are byte-identical, E3): {slug: s}
COSTS = "costs.json"  # the next build-all's shard weights (G167)


class ReleaseError(RuntimeError):
    pass


@dataclass(frozen=True)
class Key:
    dataset: str
    reference: str
    calculator: str
    budget: int
    rivens: bool = False  # riven advice searched (G95, build-all --rivens)
    melee: str = ""  # melee calculator version (G96); "": no melee builds
    answers: str = ""  # gun answer code version (G101 R6)
    melee_answers: str = ""
    search: str = ""  # search package version (G108); not part of the id
    improved: str = ""  # build-all --improve (G120): "<budget>:<release improved on>"
    reseeded: str = ""  # build-all --reseed: the release whose builds seeded it

    @property
    def id(self) -> str:
        text = f"{self.dataset}\0{self.reference}\0{self.calculator}\0{self.budget}"
        text += "\0rivens" if self.rivens else ""  # without it, ids stay as before
        text += f"\0melee:{self.melee}" if self.melee else ""
        if self.answers or self.melee_answers:
            text += f"\0answers:{self.answers}:{self.melee_answers}"
        text += f"\0improved:{self.improved}" if self.improved else ""
        text += f"\0reseeded:{self.reseeded}" if self.reseeded else ""
        return hashlib.sha256(text.encode()).hexdigest()[:16]


@contextmanager
def lock(releases: Path) -> Iterator[None]:
    """Held for a whole build-all run, before any work starts."""
    releases.mkdir(parents=True, exist_ok=True)
    with staged.exclusive(releases / ".lock", "build-all"):
        yield


def publish(
    releases: Path,
    key: Key,
    gamedata: Path,
    reference: Path,
    builds: Iterable[WeaponBuilds | MeleeWeaponBuilds],
    expected: set[str],
    *,
    answer: answer_files.Answer,
    workers: int = 1,
    today: str | None = None,
    inputs: dict[str, str] | None = None,
    parts: Parts | None = None,
    melee: set[str] | None = None,
    melee_keys: dict[str, str] | None = None,
    check: Callable[[Path], None] = lambda _: None,
    costs: Mapping[str, float] | None = None,
) -> Path:
    """Write the release from `builds` (guns and melee, consumed as they come), validate,
    switch `current`. `expected`: the slug of every gun that must have builds; `melee`: of
    every melee weapon (None: the release has no melee builds). `answer` makes each weapon's
    stored /builds answer, on up to `workers` processes. The caller holds `lock`.
    `updates.json` compares it with the current release (U10); `inputs` and `melee_keys`
    (per-weapon input keys, U3) go to `inputs.json` and `melee_inputs.json` for the next
    incremental run, `parts` (the gun keys' parts, G170) to `PARTS`; `costs` (seconds by
    slug, filled as `builds` are consumed) to `COSTS` beside the releases, for the next run's
    shard split (G167). `check` gets the written
    folder before `current` moves; if it raises, the folder stays for the next run to resume
    from (G121)."""
    recover(releases)
    for leftover in releases.glob(".*.tmp*"):  # interrupted runs; none is running (`lock`)
        if leftover.is_dir():
            shutil.rmtree(leftover)
        else:
            leftover.unlink()

    def fill(temp: Path) -> None:
        shutil.copytree(gamedata, temp / "gamedata")
        data = load(temp / "gamedata")
        copied = data.meta.dataset_hash
        if copied != key.dataset:
            raise ReleaseError(f"gamedata/ changed during the run ({key.dataset} -> {copied})")
        shutil.copytree(reference, temp / "reference")
        (temp / "builds").mkdir()
        (temp / MELEE).mkdir()
        statuses: Counter[str] = Counter()
        melee_statuses: Counter[str] = Counter()
        unplaced = 0
        primers: dict[str, tuple[float, float, float]] = {}
        for b in builds:
            if isinstance(b, MeleeWeaponBuilds):
                (temp / MELEE / f"{b.slug}.json").write_bytes(dump(b))
                melee_statuses.update(x.status for x in b.builds)
                continue
            (temp / "builds" / f"{b.slug}.json").write_bytes(dump(b))
            first = b.variants[0] if b.variants else None
            if first and first.primer and first.primer_numbers:
                n, rec = first.primer_numbers, first.recommended.score
                primers[b.slug] = (first.primer.score, n.status_types, rec)
            for v in b.variants:
                extra = [b for b in (v.primer, v.single_target, v.frame) if b]
                for build in (v.max, v.recommended, *v.factions.values(), *extra):
                    statuses[build.status] += 1
                    unplaced += build.forma is None
        _validate(temp / "builds", expected, WeaponBuilds)
        _validate(temp / MELEE, melee or set(), MeleeWeaponBuilds)
        (temp / PRIMERS).write_bytes(dump({"good": good_primers(primers)}))
        weapons: list[answer_files.Weapon] = [(AnswerKind.GUNS, s) for s in sorted(expected)]
        weapons += [(AnswerKind.MELEE, s) for s in sorted(melee or ())]
        served = Release(temp, key.id, key.dataset, melee is not None)
        answer_files.write(served, data, weapons, answer, workers)
        answer_files.validate(temp, key.id, weapons)
        check(temp)
        manifest: dict[str, object] = {
            "id": key.id,
            "dataset_hash": key.dataset,
            "reference_hash": key.reference,
            "calculator_version": key.calculator,
            "answers_version": key.answers,
            "search_version": key.search,
            "budget": key.budget,
            "rivens": key.rivens,
            "weapons": len(expected),
            "builds": dict(sorted(statuses.items())),
            "no_forma_layout": unplaced,
        }
        if melee is not None:
            manifest |= {
                "melee_calculator_version": key.melee,
                "melee_answers_version": key.melee_answers,
                "melee_weapons": len(melee),
                "melee_builds": dict(sorted(melee_statuses.items())),
            }
        (temp / "manifest.json").write_bytes(dump(manifest))
        if inputs is not None:
            (temp / INPUTS).write_bytes(dump(dict(sorted(inputs.items()))))
        if parts is not None:
            (temp / PARTS).write_bytes(dump(parts))
        if melee_keys is not None:
            (temp / melee_inputs.INPUTS).write_bytes(dump(dict(sorted(melee_keys.items()))))
        update_entries.write(
            temp, current(releases), key.id, today or datetime.date.today().isoformat()
        )

    slot = _slot(releases, key.id)  # same key again: the live copy is the backup
    staged.swap_in(slot, fill, sync=True)
    served = current(releases)  # what a running server serves until it sees the new pointer
    staged.write_file(releases / POINTER, (key.id + "\n").encode(), sync=True)
    if costs is not None:
        slugs = sorted(expected | (melee or set()))
        staged.write_file(releases / COSTS, dump({s: costs[s] for s in slugs if s in costs}))
    _prune(releases, {key.id, *([served.name] if served is not None else [])})
    return slot.target


def recover(releases: Path) -> None:
    """Undo a same-id republish that crashed between its two renames, so `current` names a
    folder again (`staged.recover`). The caller holds `lock`, or no build-all runs."""
    for old in releases.glob(".*.tmp.old") if releases.is_dir() else ():
        staged.recover(_slot(releases, old.name.removeprefix(".").removesuffix(".tmp.old")))


def recover_idle(releases: Path) -> bool:
    """At app start: `recover` unless a build-all holds the lock (its own start recovers);
    False when it could not run."""
    try:
        with lock(releases):
            recover(releases)
    except (staged.StoreError, OSError):
        return False
    return True


def _slot(releases: Path, release_id: str) -> staged.Slot:
    return staged.Slot.beside(releases / release_id, "tmp", "tmp.old", locked=False)


def _validate(
    builds: Path, expected: set[str], schema: type[WeaponBuilds] | type[MeleeWeaponBuilds]
) -> None:
    found = {p.stem for p in builds.glob("*.json")}
    if found != expected:
        missing = sorted(expected - found)
        extra = sorted(found - expected)
        raise ReleaseError(
            f"{builds.name} do not match the weapons: missing {missing}, extra {extra}"
        )
    for p in sorted(builds.glob("*.json")):
        schema.model_validate_json(p.read_bytes())


def _prune(releases: Path, keep: set[str]) -> None:
    """Never remove `keep` (`current` and the release served before it); the newest others
    fill up to `KEEP` in all."""
    others = [p for p in releases.iterdir() if p.is_dir() and not p.name.startswith(".")]
    others = sorted(
        (p for p in others if p.name not in keep), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for old in others[max(0, KEEP - len(keep)) :]:
        shutil.rmtree(old)

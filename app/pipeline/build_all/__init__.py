"""`wfb build-all`: every gun's and melee weapon's builds, in parallel, into a new release
(PLAN Q28b, C4, G16, G96).

Workers are spawned with `PYTHONHASHSEED=0` and each loads the dataset once. Results are
written as weapons finish (one file each, manifest counts are order-free), so the release
does not depend on the worker count or finishing order. Weapons whose input key matches the
current release's are copied from it instead of searched (G90 U3, `gun_inputs`,
`melee_inputs`); guns and melee have their own calculator version. A weapon whose key
changed only through calculator code goes through the result gate (G108, `triage`,
`optimize.scoring.gate`): its stored builds are re-scored and kept, or searched again where a probe
beats them. Every other search climbs first from the weapon's builds in the current release
(G119), so a data change never loses a better stored build. `improve`: an unchanged or gated
weapon with builds that ended at the budget is searched on instead, each such build from
itself with that budget (never ending below it), its other builds gated (G120). `reseed`:
every gun with stored builds is searched again with no gate, each search seeded with the
gun's stored builds (wiki buildAll_09). A stopped run's finished weapons are reused by
the next run of the same release (G121, `resume`). Each weapon's search seconds are kept
beside the releases; a shard's weapons are chosen by them (G167, `costs`).
"""

import dataclasses
import itertools
import os
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.answers.stored_answer import Answers
from app.gamedata import versions
from app.gamedata.release import current
from app.gamedata.store import load
from app.gamedata.versions import GUN_ANSWERS, MELEE_ANSWERS, MELEE_SEARCH
from app.optimize.search import MAX_EVALUATIONS
from app.pipeline import costs, flags, release_writer, resume, search_pool, stored, triage
from app.pipeline.build_all.plan import slowest_first, triage_all
from app.pipeline.build_all.progress import Report
from app.pipeline.build_all.searches import publish
from app.pipeline.gun_inputs import gun_keys, gun_parts
from app.pipeline.melee_inputs import melee_keys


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
    the i-th of n parts of equal weight (`costs.split`, the same on a re-run), keep them for a
    later run to resume (no release; wiki buildAll_10 §6). `plan`: stop before any search and
    report the count to search."""
    started = time.monotonic()
    with release_writer.lock(paths.releases):  # fail now, not after the night's work
        release_writer.recover(paths.releases)  # before `current` is read
        data = load(paths.gamedata)
        key = release_writer.Key(
            data.meta.dataset_hash,
            versions.tree_hash(paths.reference, "*.json"),
            versions.calculator_version(paths.app),
            budget,
            rivens,
            versions.calculator_version(paths.app, MELEE_SEARCH),
            versions.calculator_version(paths.app, GUN_ANSWERS),
            versions.calculator_version(paths.app, MELEE_ANSWERS),
            versions.search_version(paths.app),
        )
        keys = gun_keys(data, key.calculator, budget, rivens)
        parts = gun_parts(data, key.calculator, budget, rivens)
        mkeys = melee_keys(data, key.melee, budget)
        previous = current(paths.releases)
        guns, melee = triage_all(previous, data, key, keys, mkeys, parts)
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
        if plan:
            left = len(todo) - len(done)
            return [f"release {key.id}: {left} to gate or search", f"todo={left}"]
        if shard is not None:  # before `done` goes: a re-run shard keeps its own weapons
            todo = costs.split(todo, costs.weights(paths.releases, gated | seeds), shard)
        todo = [s for s in todo if s not in done]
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
        report = Report(len(todo), started, progress, gated, tally, outcomes, guns.reseeded)
        spent = costs.read(paths.releases) | resume.seconds(paths.releases, key.id)
        recorder = costs.Recorder(spent, {}, tally, gated)
        kept = itertools.chain(stored.kept(previous, guns.copied, copied), done.values())
        baseline = current(against) if against is not None else previous
        accepted: list[flags.Flag] = []
        folder = publish(
            paths,
            data,
            key,
            (keys, mkeys),
            parts,
            todo,
            kept,
            workers,
            budget,
            report,
            recorder,
            Answers(paths.img),
            seeds,
            (guns.improved | melee.improved, improve or 0),
            guns.reseeded,
            guns.targeted,
            lambda temp: accepted.extend(flags.of_release(temp, baseline, accept)),
            resume.keep(paths.releases, key.id, previous, shard, spent) if shard else None,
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

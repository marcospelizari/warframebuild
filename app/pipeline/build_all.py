"""`wfb build-all`: every gun's and melee weapon's builds, in parallel, into a new release
(PLAN Q28b, C4, G16, G96).

Workers are spawned with `PYTHONHASHSEED=0` and each loads the dataset once. Results are
written as weapons finish (one file each, manifest counts are order-free), so the release
does not depend on the worker count or finishing order. Weapons whose input key matches the
current release's are copied from it instead of searched (G90 U3, `gun_inputs`,
`melee_inputs`); guns and melee have their own calculator version, so a change to one
class's code searches only that class again.
"""

import itertools
import json
import os
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from app.gamedata import release as gamedata_release
from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee_builds import MeleeWeaponBuilds
from app.gamedata.release import GUN_ANSWERS, MELEE, MELEE_ANSWERS, MELEE_SEARCH, current
from app.gamedata.store import GameData, load
from app.optimize.melee_builds import modes
from app.optimize.search import MAX_EVALUATIONS
from app.pipeline import melee_inputs, release, search_pool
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
) -> list[str]:
    """`rivens`: also the riven advice beside each Recommended build (G95; slower).
    `answer`: makes each weapon's stored /builds answer (the API's `Answers`)."""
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
        )
        keys = gun_keys(data, key.calculator, budget, rivens)
        mkeys = melee_keys(data, key.melee, budget)
        previous = current(paths.releases)
        copied = _unchanged(previous, keys)
        mcopied = _unchanged(previous, mkeys, melee_inputs.INPUTS, MELEE)
        guns = [s for s in sorted(keys) if s not in copied]
        melee = [s for s in sorted(mkeys) if s not in mcopied]
        todo = slowest_first(data, guns + melee)
        workers = workers or os.cpu_count() or 1
        progress(
            f"build-all: {len(keys)} guns and {len(mkeys)} melee, {len(todo)} to search, "
            f"{len(copied) + len(mcopied)} unchanged (copied from the current release); "
            f"{workers} workers, budget {budget}{', riven advice' if rivens else ''}; "
            "one line per searched weapon (the first may take minutes); Ctrl+C stops"
        )
        assert previous is not None or not copied | mcopied
        kept: Iterator[Stored] = (
            itertools.chain(
                (_read(previous, s) for s in sorted(copied)),
                (_read_melee(previous, s) for s in sorted(mcopied)),
            )
            if previous
            else iter(())
        )
        folder = _publish(
            paths, data, key, (keys, mkeys), todo, kept, workers, budget, started, progress, answer
        )
    minutes = (time.monotonic() - started) / 60
    return [
        f"release {key.id}: {len(keys)} guns ({len(guns)} searched, {len(copied)} copied), "
        f"{len(mkeys)} melee ({len(melee)} searched, {len(mcopied)} copied), "
        f"budget {budget}, {minutes:.1f} min",
        f"written to {folder}, now current",
    ]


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


def _unchanged(
    previous: Path | None, keys: dict[str, str], inputs: str = INPUTS, folder: str = "builds"
) -> set[str]:
    """Weapons whose input key matches the current release's and whose builds file is there."""
    if previous is None:
        return set()
    try:
        before = json.loads((previous / inputs).read_bytes())
    except (OSError, ValueError):
        return set()  # release made before U3 (or before melee builds): search every one
    return {
        s
        for s, k in keys.items()
        if before.get(s) == k and (previous / folder / f"{s}.json").is_file()
    }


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
    started: float,
    progress: Callable[[str], None],
    answer: Answer,
) -> Path:
    guns, melee = keys

    def publish(searched: Iterator[Stored]) -> Path:
        builds = itertools.chain(kept, _reported(searched, len(todo), started, progress))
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
        data, paths.gamedata, todo, workers, budget, publish, rivens=key.rivens
    )


def _reported(
    results: Iterator[Stored], total: int, started: float, progress: Callable[[str], None]
) -> Iterator[Stored]:
    for done, b in enumerate(results, 1):
        progress(f"{done}/{total} {b.slug} ({(time.monotonic() - started) / 60:.1f} min)")
        yield b

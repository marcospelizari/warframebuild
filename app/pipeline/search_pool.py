"""Worker processes for build-all and sample: each weapon's plan (`optimize.builds.plan`
for guns, `optimize.melee_builds.plan` for melee) is split into single searches, so one
weapon can use many workers and no long one runs alone at the end. A weapon already started
gets its next tasks before a new one starts. Slugs are unique across guns and melee."""

import multiprocessing
import os
import time
from collections import deque
from collections.abc import Callable, Generator, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from pathlib import Path
from typing import Any

from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee import MeleeWeapon
from app.gamedata.melee_builds import MeleeWeaponBuilds
from app.gamedata.store import GameData, load
from app.optimize import builds, melee_builds
from app.optimize.builds import Found, Task
from app.optimize.melee_builds import MeleeBuild, MeleeSearch
from app.pipeline import release

Stored = WeaponBuilds | MeleeWeaponBuilds
Job = Task | MeleeSearch
Answer = Found | MeleeBuild
Plan = Generator[Sequence[Job], Any, Stored]

_data: GameData | None = None  # per worker process
_melee: dict[str, MeleeWeapon] = {}
_error: str | None = None


def search[T](
    data: GameData,
    gamedata: Path,
    slugs: list[str],
    workers: int,
    budget: int,
    consume: Callable[[Iterator[Stored]], T],
    busy: dict[str, float] | None = None,
    rivens: bool = False,
) -> T:
    """Search `slugs`, guns and melee (started in this order); `consume` gets each weapon's
    builds when its last task ends. `busy`, if given, gets each weapon's summed task time in
    seconds. `rivens`: each gun plan adds the riven advice (G95)."""
    if not slugs:
        return consume(iter(()))
    seed = os.environ.get("PYTHONHASHSEED")
    os.environ["PYTHONHASHSEED"] = "0"  # inherited by the spawned workers only (G16)
    try:
        with ProcessPoolExecutor(
            workers,
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_load,
            initargs=(gamedata, data.meta.dataset_hash),
        ) as pool:
            try:
                return consume(
                    _scheduled(
                        pool, data, slugs, workers, budget, {} if busy is None else busy, rivens
                    )
                )
            except BaseException:
                _stop(pool)
                raise
    finally:
        if seed is None:
            del os.environ["PYTHONHASHSEED"]
        else:
            os.environ["PYTHONHASHSEED"] = seed


def _scheduled(
    pool: ProcessPoolExecutor,
    data: GameData,
    slugs: list[str],
    workers: int,
    budget: int,
    busy: dict[str, float],
    rivens: bool,
) -> Iterator[Stored]:
    new = deque(slugs)
    ready: deque[tuple[str, int, Job]] = deque()  # started weapons' tasks first
    plans: dict[str, Plan] = {}
    answers: dict[str, list[Answer | None]] = {}
    running: dict[Future[tuple[Answer, float]], tuple[str, int]] = {}
    melee = {w.slug: w for w in data.melee}

    def queue(slug: str, batch: Sequence[Job]) -> None:
        assert batch, f"{slug}: empty round"  # would drop the gun from the release silently
        answers[slug] = [None] * len(batch)
        ready.extendleft(reversed([(slug, i, t) for i, t in enumerate(batch)]))

    while True:
        while len(running) < workers and (ready or new):
            if not ready:
                slug = new.popleft()
                plans[slug] = (
                    _melee_plan(data, melee[slug])
                    if slug in melee
                    else builds.plan(data, data.weapon_by_slug[slug], rivens)
                )
                queue(slug, next(plans[slug]))
                continue
            slug, i, task = ready.popleft()
            running[pool.submit(_task, slug, task, budget)] = (slug, i)
        if not running:
            return
        done, _ = wait(running, return_when=FIRST_COMPLETED)
        for future in done:
            slug, i = running.pop(future)
            found, seconds = future.result()
            busy[slug] = busy.get(slug, 0.0) + seconds
            answers[slug][i] = found
            if any(a is None for a in answers[slug]):
                continue
            batch = [a for a in answers.pop(slug) if a is not None]
            try:
                queue(slug, plans[slug].send(batch))
            except StopIteration as stop:
                del plans[slug]
                yield stop.value


def _melee_plan(data: GameData, weapon: MeleeWeapon) -> Plan:
    return melee_builds.stored((yield from melee_builds.plan(data, weapon)))


def _stop(pool: ProcessPoolExecutor) -> None:
    """End now: a running search can take minutes and Ctrl+C would otherwise wait for it.
    ProcessPoolExecutor has no public kill before Python 3.14 (terminate_workers)."""
    for process in list(pool._processes.values()):
        process.kill()
    pool.shutdown(wait=False, cancel_futures=True)


def _load(gamedata: Path, dataset: str) -> None:
    """Never raises: a failing initializer breaks the pool and hides the reason."""
    global _data, _melee, _error
    try:
        _data = load(gamedata)
        _melee = {w.slug: w for w in _data.melee}
        if _data.meta.dataset_hash != dataset:
            _error = f"gamedata/ changed during the run ({dataset} -> {_data.meta.dataset_hash})"
    except Exception as error:
        _error = f"worker could not load gamedata/: {error}"


def _task(slug: str, task: Job, budget: int) -> tuple[Answer, float]:
    if _error or _data is None:
        raise release.ReleaseError(_error or "worker started without its dataset")
    started = time.monotonic()
    found: Answer
    if isinstance(task, MeleeSearch):
        found = melee_builds.run(_data, _melee[slug], task, budget)
    else:
        found = builds.run(_data, _data.weapon_by_slug[slug], task, budget)
    return found, time.monotonic() - started

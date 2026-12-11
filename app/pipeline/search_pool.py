"""Worker processes for build-all and sample: each weapon's plan (`optimize.builds.plan`
for guns, `optimize.melee.builds.plan` for melee) is split into single searches, so one
weapon can use many workers and no long one runs alone at the end. A weapon already started
gets its next tasks before a new one starts. Slugs are unique across guns and melee."""

import time
from collections import deque
from collections.abc import Callable, Generator, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.gamedata.builds import SearchedBuild, WeaponBuilds
from app.gamedata.melee.builds import MeleeWeaponBuilds
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.store import GameData, load
from app.optimize import builds
from app.optimize.build_tasks import Found, Search, Task, run
from app.optimize.melee import builds as melee_builds
from app.optimize.melee.builds import MeleeBuild, MeleeSearch
from app.optimize.scoring.searches import PASSES
from app.pipeline import release_writer
from app.pipeline.kept import gun_builds, gun_kept, gun_top, melee_kept, melee_tops
from app.pipeline.workers import spawned, stop

Stored = WeaponBuilds | MeleeWeaponBuilds
Job = Task | MeleeSearch
Answer = Found | MeleeBuild
Plan = Generator[Sequence[Job], Any, Stored]


@dataclass
class Tally:
    """One weapon's searches: builds kept by the result gate (G108), searched (gated or
    not), and the evaluations of each."""

    kept: int = 0
    searched: int = 0
    probes: int = 0
    evaluations: int = 0

    def add(self, found: Answer) -> None:
        r = found.result
        if r is None:
            return
        self.probes += r.probes
        if r.kept:
            self.kept += 1
        else:
            self.searched += 1
            self.evaluations += r.evaluations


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
    gated: dict[str, Stored] | None = None,
    tally: dict[str, Tally] | None = None,
    seeds: dict[str, Stored] | None = None,
    improve: tuple[set[str], int] = (set(), 0),
    reseed: set[str] | None = None,
    targeted: dict[str, frozenset[str]] | None = None,
) -> T:
    """Search `slugs`, guns and melee (started in this order); `consume` gets each weapon's
    builds when its last task ends. `busy`, if given, gets each weapon's summed task time in
    seconds. `rivens`: each gun plan adds the riven advice (G95). `gated`: stored builds of
    weapons whose searches go through the result gate (G108); `tally`, if given, gets each
    weapon's `Tally`; `seeds`: the previous release's builds of each searched weapon, which
    its searches climb from first (G119). `improve`: weapons (their stored builds in `gated`) whose
    capped builds are searched on from themselves with the given budget, the rest gated
    (G120). `reseed`: guns (stored builds in `gated`) searched again with no gate, each
    search seeded with the task's stored build, then the gun's other builds. `targeted`:
    guns (stored builds in `seeds`) whose data changed only in these mods and arcanes, each
    search at `PASSES` times less budget, climbing first from the stored build with each
    changed one put in (G170)."""
    if not slugs:
        return consume(iter(()))
    with spawned(workers, _load, (gamedata, data.meta.dataset_hash)) as pool:
        try:
            seen = _Seen(
                {} if busy is None else busy,
                gated or {},
                {} if tally is None else tally,
                seeds or {},
                *improve,
                reseed or set(),
                targeted or {},
            )
            return consume(_scheduled(pool, data, slugs, workers, budget, seen, rivens))
        except BaseException:
            stop(pool)
            raise


@dataclass(frozen=True)
class _Seen:
    busy: dict[str, float]
    gated: dict[str, Stored]
    tally: dict[str, Tally]
    seeds: dict[str, Stored]
    improved: set[str]
    improve_budget: int
    reseeded: set[str]
    targeted: dict[str, frozenset[str]]

    def job(
        self, slug: str, task: Job, budget: int
    ) -> tuple[int, SearchedBuild | None, list[SearchedBuild], frozenset[str]]:
        """The task's budget, stored build for the gate, seeds and changed items."""
        stored = self.gated.get(slug)
        kept = None if stored is None else _searched(stored, task)
        if slug in self.improved and kept is not None and kept.budget_capped:
            return self.improve_budget, None, [kept], frozenset()
        if slug in self.reseeded and isinstance(stored, WeaponBuilds):
            siblings = [b for b in gun_builds(stored) if b != kept]
            return budget, None, [kept, *siblings] if kept else siblings, frozenset()
        seed = self.seeds.get(slug)
        seeds = [b] if seed is not None and (b := _searched(seed, task)) is not None else []
        changed = self.targeted.get(slug)
        if changed is not None and seeds:
            return max(1, budget // PASSES), None, seeds, changed
        return budget, kept, seeds, frozenset()

    def previous(self, slug: str) -> Stored | None:
        """The weapon's builds in the previous release (gated or seeding): its element 1 is
        kept on a tie (G141)."""
        gated = self.gated.get(slug)
        return gated if gated is not None else self.seeds.get(slug)


def _searched(stored: Stored, task: Job) -> SearchedBuild | None:
    """`task`'s build in `stored`, if it has one."""
    if isinstance(stored, WeaponBuilds) and isinstance(task, Search):
        return gun_kept(stored, task)
    if isinstance(stored, MeleeWeaponBuilds) and isinstance(task, MeleeSearch):
        return melee_kept(stored, task)
    return None


def _scheduled(
    pool: ProcessPoolExecutor,
    data: GameData,
    slugs: list[str],
    workers: int,
    budget: int,
    seen: _Seen,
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
                before = seen.previous(slug)
                plans[slug] = (
                    _melee_plan(data, melee[slug], before)
                    if slug in melee
                    else builds.plan(data, data.weapon_by_slug[slug], rivens, gun_top(before))
                )
                queue(slug, next(plans[slug]))
                continue
            slug, i, task = ready.popleft()
            running[pool.submit(_task, slug, task, *seen.job(slug, task, budget))] = (slug, i)
        if not running:
            return
        done, _ = wait(running, return_when=FIRST_COMPLETED)
        for future in done:
            slug, i = running.pop(future)
            found, seconds = future.result()
            seen.busy[slug] = seen.busy.get(slug, 0.0) + seconds
            seen.tally.setdefault(slug, Tally()).add(found)
            answers[slug][i] = found
            if any(a is None for a in answers[slug]):
                continue
            batch = [a for a in answers.pop(slug) if a is not None]
            try:
                queue(slug, plans[slug].send(batch))
            except StopIteration as stop:
                del plans[slug]
                yield stop.value


def _melee_plan(data: GameData, weapon: MeleeWeapon, before: Stored | None) -> Plan:
    previous = melee_tops(before) if isinstance(before, MeleeWeaponBuilds) else None  # G141
    return melee_builds.stored((yield from melee_builds.plan(data, weapon, previous)))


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


def _task(
    slug: str,
    task: Job,
    budget: int,
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
    changed: frozenset[str] = frozenset(),
) -> tuple[Answer, float]:
    if _error or _data is None:
        raise release_writer.ReleaseError(_error or "worker started without its dataset")
    started = time.monotonic()
    found: Answer
    if isinstance(task, MeleeSearch):
        found = melee_builds.run(_data, _melee[slug], task, budget, kept, seeds)
    else:
        found = run(_data, _data.weapon_by_slug[slug], task, budget, kept, seeds, changed)
    return found, time.monotonic() - started

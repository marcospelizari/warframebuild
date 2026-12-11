"""One task of a gun's build plan (`builds.plan`) and how it runs: a search plus its stored
build, a swapped faction build, a what-if score or riven advice."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import partial

from app.domain.damage.damage_type import DamageType
from app.gamedata.builds import WHAT_IF, Build, PrimerNumbers, RivenAdvice, SearchedBuild
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.advice import rivens
from app.optimize.scoring.driver import enemies_for
from app.optimize.scoring.frame_build import frame_met
from app.optimize.scoring.objectives import combat_objective, primer_objective
from app.optimize.scoring.primer import numbers, primed
from app.optimize.scoring.searches import best_combat, best_max, best_primer, build_loadout
from app.optimize.scoring.single_target import single_target
from app.optimize.scoring.variants import OPTIMIZED, elements, what_if
from app.optimize.search import Result, rounded
from app.optimize.stored_build import stored_build


class SearchKind(StrEnum):
    COMBAT = "combat"  # 1 / combat cost: Recommended, factions, Single-target, frame
    MAX = "max"  # raw damage, no enemy
    PRIMER = "primer"  # follow-up damage on primed enemies (G49)


@dataclass(frozen=True)
class Search:
    """One search and its stored build. faction None: Recommended (every enemy);
    `single_target`: on the data without Galvanized kill stacks (G100); `frame`: on the data
    with Warframe-state perk effects met (G118)."""

    kind: SearchKind
    bonus: DamageType | None
    faction: str | None = None
    single_target: bool = False
    frame: bool = False


@dataclass(frozen=True)
class Swap:
    """`base` (element 1's faction build) with element 2 swapped in, re-scored (G15)."""

    base: Result
    top: DamageType
    second: DamageType
    faction: str


@dataclass(frozen=True)
class RivenTask:
    """Riven advice beside `base`, element 1's Recommended or Single-target (G95; build-all
    --rivens)."""

    base: Result
    bonus: DamageType | None
    single_target: bool = False


@dataclass(frozen=True)
class WhatIf:
    """`base` (element 1's Recommended) scored with `element` as the bonus (G85 rows)."""

    base: Result
    element: DamageType


Task = Search | Swap | WhatIf | RivenTask


@dataclass(frozen=True)
class Found:
    result: Result | None  # Search only
    build: Build | None  # Search, Swap
    value: float | None = None  # WhatIf
    primer: PrimerNumbers | None = None  # Primer search
    riven: RivenAdvice | None = None  # RivenTask: None when the gun takes no riven we know


def run(
    data: GameData,
    weapon: Weapon,
    task: Task,
    budget: int,
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
    changed: frozenset[str] = frozenset(),
) -> Found:
    """One task: a search plus its stored build, a swapped faction build, or a what-if.
    `kept`: a Search's stored build for the result gate (G108); `seeds`: builds the search
    climbs from first (G119); `changed`: mods and arcanes put into the first seed (G170)."""
    scope = _scope(weapon)
    if isinstance(task, Search | RivenTask) and task.single_target:
        data = single_target(data)
    if isinstance(task, Search) and task.frame:
        data = frame_met(data)
    if isinstance(task, RivenTask):
        advice = rivens.advise(data, weapon, task.base, task.bonus)
        return Found(None, None, riven=rivens.stored(advice) if advice else None)
    if isinstance(task, WhatIf):
        value = what_if(data, weapon, task.base, task.element, combat_objective(data))
        return Found(None, None, rounded(value))
    if isinstance(task, Swap):
        swap = [f"what-if: {task.top.value} build, not optimized for {task.second.value}"]
        score = what_if(data, weapon, task.base, task.second, combat_objective(data, task.faction))
        r = task.base
        swapped = Result(r.mods, r.exilus, r.picks, score, r.status, 0)
        enemies = enemies_for(data, task.faction)
        return Found(None, stored_build(data, weapon, swapped, task.second, enemies, swap, WHAT_IF))
    return _SEARCHES[task.kind](data, weapon, task, budget, kept, seeds, changed, scope)


def _max(
    data: GameData,
    weapon: Weapon,
    task: Search,
    budget: int,
    kept: SearchedBuild | None,
    seeds: Sequence[SearchedBuild],
    changed: frozenset[str],
    scope: list[str],
) -> Found:
    found = best_max(data, weapon, task.bonus, budget, kept, seeds, changed)
    return Found(found, stored_build(data, weapon, found, task.bonus, None, scope))


def _primer(
    data: GameData,
    weapon: Weapon,
    task: Search,
    budget: int,
    kept: SearchedBuild | None,
    seeds: Sequence[SearchedBuild],
    changed: frozenset[str],
    scope: list[str],
) -> Found:
    found = best_primer(data, weapon, task.bonus, budget, kept, seeds, changed)
    primer = partial(primer_objective, data)
    build = stored_build(data, weapon, found, task.bonus, None, scope, None, primer, aura=False)
    lo = build_loadout(data, weapon, found.mods, found.exilus, found.picks, task.bonus)
    return Found(found, build, primer=numbers(primed(lo, data.enemies, data.status_rules)))


def _combat(
    data: GameData,
    weapon: Weapon,
    task: Search,
    budget: int,
    kept: SearchedBuild | None,
    seeds: Sequence[SearchedBuild],
    changed: frozenset[str],
    scope: list[str],
) -> Found:
    found = best_combat(data, weapon, task.faction, task.bonus, budget, kept, seeds, changed)
    enemies = enemies_for(data, task.faction)
    return Found(found, stored_build(data, weapon, found, task.bonus, enemies, scope))


_SEARCHES = {SearchKind.COMBAT: _combat, SearchKind.MAX: _max, SearchKind.PRIMER: _primer}


def _scope(weapon: Weapon) -> list[str]:
    rolls = elements(weapon)
    return [f"elements: top {min(OPTIMIZED, len(rolls))} of {len(rolls)}"] if rolls else []

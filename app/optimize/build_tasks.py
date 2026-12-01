"""One task of a gun's build plan (`builds.plan`) and how it runs: a search plus its stored
build, a swapped faction build, a what-if score or riven advice."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from typing import Literal

from app.domain.effects import DamageType
from app.gamedata.builds import Build, PrimerNumbers, RivenAdvice, SearchedBuild
from app.gamedata.enemies import Enemy
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize import rivens
from app.optimize.frame_build import frame_met
from app.optimize.primer import numbers, primed
from app.optimize.scoring import (
    best_combat,
    best_max,
    best_primer,
    build_loadout,
    combat_objective,
    primer_objective,
)
from app.optimize.search import Result, rounded
from app.optimize.single_target import single_target
from app.optimize.stored_build import stored_build
from app.optimize.variants import OPTIMIZED, elements, what_if


@dataclass(frozen=True)
class Search:
    """One search and its stored build. faction None: Recommended (every enemy);
    `single_target`: on the data without Galvanized kill stacks (G100); `frame`: on the data
    with Warframe-state perk effects met (G118)."""

    kind: Literal["combat", "max", "primer"]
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
) -> Found:
    """One task: a search plus its stored build, a swapped faction build, or a what-if.
    `kept`: a Search's stored build for the result gate (G108); `seeds`: builds the search
    climbs from first (G119)."""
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
        enemies = _enemies_of(data, task.faction)
        return Found(
            None, stored_build(data, weapon, swapped, task.second, enemies, swap, "what_if")
        )
    if task.kind == "max":
        found = best_max(data, weapon, task.bonus, budget, kept, seeds)
        return Found(found, stored_build(data, weapon, found, task.bonus, None, scope))
    if task.kind == "primer":
        found = best_primer(data, weapon, task.bonus, budget, kept, seeds)
        primer = partial(primer_objective, data)
        build = stored_build(data, weapon, found, task.bonus, None, scope, None, primer, aura=False)
        lo = build_loadout(data, weapon, found.mods, found.exilus, found.picks, task.bonus)
        return Found(found, build, primer=numbers(primed(lo, data.enemies, data.status_rules)))
    found = best_combat(data, weapon, task.faction, task.bonus, budget, kept, seeds)
    enemies = data.enemies if task.faction is None else _enemies_of(data, task.faction)
    return Found(found, stored_build(data, weapon, found, task.bonus, enemies, scope))


def _scope(weapon: Weapon) -> list[str]:
    rolls = elements(weapon)
    return [f"elements: top {min(OPTIMIZED, len(rolls))} of {len(rolls)}"] if rolls else []


def _enemies_of(data: GameData, faction: str) -> list[Enemy]:
    return [e for e in data.enemies if e.faction == faction]

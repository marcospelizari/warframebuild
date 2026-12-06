"""Gun build searches (PLAN G4): Max, Recommended and faction builds, Primer. Faction damage
mods only in their own faction's build."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from itertools import combinations

from app.domain.damage.damage_type import DamageType
from app.domain.damage.elements import PRIMER_ORDER
from app.domain.enemies.faction import Faction
from app.domain.mods.conditions import NO_KILLS, KillTimes
from app.domain.mods.effects import KILL, Stat
from app.gamedata.builds import SearchedBuild
from app.gamedata.models import Arcane, Mod, Perk, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.candidates import Slotted, arcane_fits, counted, pool
from app.optimize.fight.conditions import kill_triggered, met_kills
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.scoring.driver import (
    Scorer,
    enemies_for,
    search_build,
    split_picks,
    tier_options,
)
from app.optimize.scoring.gate import searched
from app.optimize.scoring.objectives import (
    RankedObjective,
    combat_ranked,
    kill_schedule,
    max_objective,
    primer_objective,
    untied,
)
from app.optimize.search import MAX_EVALUATIONS, Option, Result

PASSES = 3  # searches at most, each at the last winner's kill times (G155)


def best_primer(
    data: GameData,
    weapon: Weapon,
    bonus: DamageType | None = None,
    budget: int = MAX_EVALUATIONS,
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
) -> Result:
    """The primer pool (radius mods too), no faction mods: the follow-up does the damage.
    `kept`: a stored build for the result gate (G108), `seeds`: builds to climb from first
    (G119), in every search here."""
    found = pool(weapon, data.mods.mods, data.mods.sets, primer=True).mods
    mods = [m for m in found if not _bane(m)]
    objective = untied(primer_objective(data))
    return _search(data, weapon, mods, objective, bonus, budget, element_starts(mods), kept, seeds)


def element_starts(mods: Sequence[Mod]) -> list[list[Mod]]:
    """The strongest plain element mod of each primary element, in every combination, most
    elements first: a primer gains from a combined element (Viral) only once both halves
    are on, which one-mod moves cannot reach (G49)."""
    best: dict[DamageType, Mod] = {}
    for m in sorted(mods, key=lambda m: m.unique_name):
        if len(m.effects.effects) != 1:
            continue
        e = m.effects.effects[0]
        if e.stat != Stat.ELEMENT or e.damage_type not in PRIMER_ORDER:
            continue
        held = best.get(e.damage_type)
        if held is None or e.value > held.effects.effects[0].value:
            best[e.damage_type] = m
    kinds = [t for t in PRIMER_ORDER if t in best]
    return [
        [best[t] for t in combo]
        for size in range(len(kinds), 0, -1)
        for combo in combinations(kinds, size)
    ]


def pair_starts(mods: Sequence[Mod]) -> list[list[Mod]]:
    """`element_starts` of exactly two elements: the search starts for one combined element."""
    return [s for s in element_starts(mods) if len(s) == 2]


def best_max(
    data: GameData,
    weapon: Weapon,
    bonus: DamageType | None = None,
    budget: int = MAX_EVALUATIONS,
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
) -> Result:
    """`bonus`: the progenitor bonus element (Kuva/Tenet/Coda, G15). Climbs from each pair of
    element mods too, as `best_combat`."""
    mods = [
        m for m in pool(weapon, data.mods.mods, data.mods.sets).mods if not _bane(m)
    ]  # no faction: no use
    objective = untied(max_objective(data))
    every = enemies_for(data, None)
    return _search(
        data,
        weapon,
        mods,
        objective,
        bonus,
        budget,
        pair_starts(mods),
        kept,
        seeds,
        lambda lo: kill_schedule(data, lo, every),
    )


def best_combat(
    data: GameData,
    weapon: Weapon,
    faction: str | None = None,
    bonus: DamageType | None = None,
    budget: int = MAX_EVALUATIONS,
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
) -> Result:
    """`faction`: that faction's build; None: Recommended (every faction, no faction mods).
    Climbs from each pair of element mods too: a combined element (Viral) pays only once
    both halves are on (G49, G119); single moves add the rest."""
    objective = combat_ranked(data, faction)
    mods = combat_mods(data, weapon, faction)
    fought = enemies_for(data, faction)
    return _search(
        data,
        weapon,
        mods,
        objective,
        bonus,
        budget,
        pair_starts(mods),
        kept,
        seeds,
        lambda lo: kill_schedule(data, lo, fought),
    )


def combat_mods(data: GameData, weapon: Slotted, faction: str | None) -> list[Mod]:
    """The pool without faction damage mods, except those of `faction`'s enemies."""
    banes = {e.bane for e in data.enemies if e.faction == faction} if faction else set()
    return [m for m in pool(weapon, data.mods.mods, data.mods.sets).mods if _allowed(m, banes)]


def choices(data: GameData, weapon: Weapon) -> list[list[Option]]:
    """Choice slots: the arcane, then one per Incarnon EVO tier; only entries `counted` (R6,
    G102); None = empty or a perk without damage effects."""
    incarnon = data.incarnon_by_id.get(weapon.unique_name)
    perks = incarnon.perks if incarnon else []
    return [arcane_options(data, weapon), *tier_options(perks, lambda p: counted(p.effects))]


def arcane_options(data: GameData, weapon: Slotted) -> list[Option]:
    """The arcane slot: empty, or a fitting arcane that is `counted` (R6, G102)."""
    arcanes: list[Option] = [None]
    arcanes += [
        a
        for a in sorted(data.arcanes, key=lambda a: a.unique_name)
        if arcane_fits(weapon, a) and counted(a.effects)
    ]
    return arcanes


def build_loadout(
    data: GameData,
    weapon: Weapon,
    mods: list[Mod],
    exilus: Mod | None,
    picks: Sequence[Option],
    bonus: DamageType | None = None,
) -> Loadout:
    """The loadout of a searched build: choice slots = arcane, then one perk per EVO tier."""
    arcane, perks = split_picks(picks)
    return loadout(
        weapon,
        mods,
        bonus,
        data.incarnon_by_id.get(weapon.unique_name),
        [p.name for p in perks],
        arcane=arcane,
        sets=data.set_by_id,
        exilus=exilus,
    )


def _search(
    data: GameData,
    weapon: Weapon,
    mods: Sequence[Mod],
    objective: RankedObjective,
    bonus: DamageType | None,
    budget: int,
    starts: Sequence[Sequence[Mod]] = (),
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
    schedule: Callable[[Loadout], KillTimes] | None = None,
) -> Result:
    """With `schedule` (a build's kill times from 0 stacks) and a kill-stack effect to pick,
    up to `PASSES` searches of `budget` each: each scores every build at the kill times of
    the last one's winner (the first at none) and climbs from that winner first; it ends
    when a winner repeats. The winner is the one
    `objective` ranks best at its own kill times (G155)."""
    slots = choices(data, weapon)

    def scored(times: KillTimes | None) -> Scorer:
        def score(
            regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
        ) -> tuple[float, float]:
            lo = build_loadout(data, weapon, regular, exilus, picks, bonus)
            return objective(lo if times is None else replace(lo, kill_times=times))

        return score

    if schedule is None or not _kill_stacks(data, weapon, mods, slots):
        return search_build(weapon, mods, scored(None), budget, slots, starts, kept, seeds)
    times, last, spent = NO_KILLS, None, 0
    best: tuple[tuple[float, float], Result] | None = None
    for _ in range(PASSES):
        climbs = [searched(last), *seeds] if last else seeds
        r = search_build(weapon, mods, scored(times), budget, slots, starts, kept, climbs)
        spent += r.evaluations
        if last is not None and _build(r) == _build(last):
            break
        lo = build_loadout(data, weapon, r.mods, r.exilus, r.picks, bonus)
        rank = objective(lo)
        if best is None or rank > best[0]:
            best = (rank, r)
        times, last = schedule(lo), r
    assert best is not None
    found = best[1]  # a kept build keeps its stored evaluations (`gate.settle`)
    return replace(found, score=best[0][0], evaluations=found.evaluations if found.kept else spent)


def _kill_stacks(
    data: GameData, weapon: Weapon, mods: Sequence[Mod], slots: Sequence[Sequence[Option]]
) -> bool:
    """A build the search may make has an effect its kills trigger: a mod, an option, a mod
    set's bonus or, aimed at heads, the gun's zoom (`kill_stacks.kill_stacked`)."""
    aiming = build_loadout(data, weapon, [], None, ()).mark is not None
    picked = [*mods, *(o for slot in slots for o in slot if isinstance(o, Arcane | Perk))]
    entries = [x.effects for x in picked]
    entries += [
        b for m in mods if m.mod_set in data.set_by_id for b in data.set_by_id[m.mod_set].bonuses
    ]
    entries += [weapon.zoom] if aiming and weapon.zoom else []
    return kill_triggered(entries, met_kills(KILL, aiming))


def _build(r: Result) -> tuple[object, ...]:
    return (*(m.unique_name for m in r.mods), r.exilus, *r.picks)


def _bane(m: Mod) -> bool:
    return any(e.stat == Stat.FACTION_DAMAGE for e in m.effects.effects)


def _allowed(m: Mod, banes: set[Faction | None]) -> bool:
    return not _bane(m) or all(
        e.faction in banes for e in m.effects.effects if e.stat == Stat.FACTION_DAMAGE
    )

"""Gun build searches (PLAN G4): Max, Recommended and faction builds, Primer. Faction damage
mods only in their own faction's build."""

from collections.abc import Sequence
from dataclasses import replace
from itertools import combinations

from app.domain.damage.damage_type import DamageType
from app.domain.damage.elements import PRIMER_ORDER
from app.domain.enemies.faction import Faction
from app.domain.mods.conditions import NO_KILLS, KillTimes
from app.domain.mods.effects import KILL, Stat
from app.gamedata.builds import BEST_FOUND, SearchedBuild
from app.gamedata.models import Arcane, Mod, Perk, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.candidates import Slotted, arcane_fits, counted, pool
from app.optimize.fight.conditions import kill_triggered, met_kills
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.scoring import forma
from app.optimize.scoring.driver import (
    Scorer,
    search_build,
    split_picks,
    tier_options,
)
from app.optimize.scoring.gate import restored, searched
from app.optimize.scoring.objectives import (
    RankedObjective,
    Scheduled,
    combat_ranked,
    combat_scheduled,
    max_objective,
    max_scheduled,
    primer_objective,
    untied,
)
from app.optimize.search import MAX_EVALUATIONS, Option, Result, rounded

PASSES = 3  # searches at most, each at the last winner's kill times (G155)


def best_primer(
    data: GameData,
    weapon: Weapon,
    bonus: DamageType | None = None,
    budget: int = MAX_EVALUATIONS,
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
    changed: frozenset[str] = frozenset(),
) -> Result:
    """The primer pool (radius mods too), no faction mods: the follow-up does the damage.
    `kept`: a stored build for the result gate (G108), `seeds`: builds to climb from first
    (G119), in every search here."""
    found = pool(weapon, data.mods.mods, data.mods.sets, primer=True).mods
    mods = [m for m in found if not _bane(m)]
    objective = untied(primer_objective(data))
    starts = element_starts(mods)
    return _search(data, weapon, mods, objective, bonus, budget, starts, kept, seeds, None, changed)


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
    changed: frozenset[str] = frozenset(),
) -> Result:
    """`bonus`: the progenitor bonus element (Kuva/Tenet/Coda, G15). Climbs from each pair of
    element mods too, as `best_combat`."""
    mods = [
        m for m in pool(weapon, data.mods.mods, data.mods.sets).mods if not _bane(m)
    ]  # no faction: no use
    objective = untied(max_objective(data))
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
        max_scheduled(data),
        changed,
    )


def best_combat(
    data: GameData,
    weapon: Weapon,
    faction: str | None = None,
    bonus: DamageType | None = None,
    budget: int = MAX_EVALUATIONS,
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
    changed: frozenset[str] = frozenset(),
) -> Result:
    """`faction`: that faction's build; None: Recommended (every faction, no faction mods).
    Climbs from each pair of element mods too: a combined element (Viral) pays only once
    both halves are on (G49, G119); single moves add the rest."""
    objective = combat_ranked(data, faction)
    mods = combat_mods(data, weapon, faction)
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
        combat_scheduled(data, faction),
        changed,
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
    schedule: Scheduled | None = None,
    changed: frozenset[str] = frozenset(),
) -> Result:
    """With `schedule` (a build's rank and its kill times from 0 stacks, from one run, as
    `objective` ranks it) and a kill-stack effect to pick,
    up to `PASSES` searches of `budget` each: each scores every build at the kill times of
    the last one's winner (the first at none) and climbs from that winner first; it ends
    when a winner repeats. The winner is the one `objective` ranks best at its own kill
    times (G155), the stored builds (`kept`, `seeds`) among them: a search never ends below
    a stored build at its own kill times. `changed`: put into the first seed, first pass (G170)."""
    slots = choices(data, weapon)

    def scored(times: KillTimes | None) -> Scorer:
        def score(
            regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
        ) -> tuple[float, float]:
            lo = build_loadout(data, weapon, regular, exilus, picks, bonus)
            return objective(lo if times is None else replace(lo, kill_times=times))

        return score

    if schedule is None or not _kill_stacks(data, weapon, mods, slots):
        return search_build(weapon, mods, scored(None), budget, slots, starts, kept, seeds, changed)
    times, last, spent = NO_KILLS, None, 0
    best: tuple[tuple[float, float], Result] | None = None
    for _ in range(PASSES):
        climbs = [searched(last), *seeds] if last else seeds
        first = changed if last is None else frozenset()
        r = search_build(weapon, mods, scored(times), budget, slots, starts, kept, climbs, first)
        spent += r.evaluations
        if last is not None and _build(r) == _build(last):
            break
        lo = build_loadout(data, weapon, r.mods, r.exilus, r.picks, bonus)
        rank, ran = schedule(lo)
        if best is None or rank > best[0]:
            best = (rank, r)
        times, last = ran, r
    assert best is not None
    found = best[1]  # a kept build keeps its stored evaluations (`gate.settle`)
    found = replace(found, evaluations=found.evaluations if found.kept else spent)
    stored = [*([kept] if kept is not None else []), *seeds]
    return _own_floor(data, weapon, mods, slots, bonus, schedule, best[0], found, stored)


def _own_floor(
    data: GameData,
    weapon: Weapon,
    mods: Sequence[Mod],
    slots: Sequence[Sequence[Option]],
    bonus: DamageType | None,
    schedule: Scheduled,
    rank: tuple[float, float],
    found: Result,
    stored: Sequence[SearchedBuild],
) -> Result:
    """`found` at its own kill times (`rank`), or a stored build that ranks higher (after
    rounding) at its own: legal, fitting with any forma (Q6), every mod and option still
    offered (`gate._floor` holds within one pass, at that pass's kill times only)."""
    best = (rank, found)
    for regular, exilus, picks in restored(mods, slots, stored):
        if not forma.fits(weapon, regular, exilus):
            continue
        own = schedule(build_loadout(data, weapon, regular, exilus, picks, bonus))[0]
        if rounded(own[0]) > rounded(best[0][0]):
            moved = replace(found, mods=regular, exilus=exilus, picks=picks, kept=False)
            best = (own, replace(moved, status=BEST_FOUND))
    return replace(best[1], score=best[0][0])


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

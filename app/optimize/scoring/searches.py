"""Gun build searches (PLAN G4): Max, Recommended and faction builds, Primer. Faction damage
mods only in their own faction's build."""

from collections.abc import Sequence
from itertools import combinations

from app.domain.damage.damage_type import DamageType
from app.domain.damage.elements import PRIMER_ORDER
from app.domain.enemies.faction import Faction
from app.domain.mods.effects import Stat
from app.gamedata.builds import SearchedBuild
from app.gamedata.models import Mod, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.candidates import Slotted, arcane_fits, counted, pool
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.scoring.driver import search_build, split_picks, tier_options
from app.optimize.scoring.objectives import (
    RankedObjective,
    combat_ranked,
    max_objective,
    primer_objective,
    untied,
)
from app.optimize.search import MAX_EVALUATIONS, Option, Result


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
    return _search(data, weapon, mods, objective, bonus, budget, pair_starts(mods), kept, seeds)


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
    return _search(data, weapon, mods, objective, bonus, budget, pair_starts(mods), kept, seeds)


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
) -> Result:
    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        return objective(build_loadout(data, weapon, regular, exilus, picks, bonus))

    slots = choices(data, weapon)
    return search_build(weapon, mods, score, budget, slots, starts, kept, seeds)


def _bane(m: Mod) -> bool:
    return any(e.stat == Stat.FACTION_DAMAGE for e in m.effects.effects)


def _allowed(m: Mod, banes: set[Faction | None]) -> bool:
    return not _bane(m) or all(
        e.faction in banes for e in m.effects.effects if e.stat == Stat.FACTION_DAMAGE
    )

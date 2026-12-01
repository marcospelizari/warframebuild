"""Build objectives (PLAN G4) and their searches: Max = damage per second on a neutral target
(G80); Recommended = combat score over every faction's representative enemies, faction
builds over one faction's (R1); Primer = the damage boost a burst gives follow-up hits (G49).
Faction damage mods only in their own faction's build."""

from collections.abc import Callable, Sequence
from itertools import combinations

from app.domain.combat import neutral_dps
from app.domain.effects import DamageType, Faction, Stat
from app.domain.headshot import Head
from app.domain.status_rules import StatusRules
from app.gamedata.builds import SearchedBuild
from app.gamedata.enemies import Enemy
from app.gamedata.models import Arcane, Mod, Perk, Weapon
from app.gamedata.store import GameData
from app.optimize import forma
from app.optimize.candidates import Slotted, arcane_fits, counted, pool
from app.optimize.combat import Combat, Horizon, combat
from app.optimize.conditions import resolve
from app.optimize.crowd import crowd_combat
from app.optimize.gate import settle
from app.optimize.loadout import Loadout, loadout
from app.optimize.primer import primed
from app.optimize.search import MAX_EVALUATIONS, Option, Result
from app.optimize.timeline import Timeline


def max_score(lo: Loadout, head: Head, rules: StatusRules) -> float:
    """Conditions held as mid-mission (G78); forms aimed at heads hit `head` (the reference
    head), body forms the body."""
    on_head = head if lo.mark is not None else None
    res = resolve(lo, on_head is not None)
    return neutral_dps(Timeline(lo, res, on_head, None, rules).events())


Objective = Callable[[Loadout], float]
Ranked = Callable[[Loadout], tuple[float, float]]  # objective, then its tie-break


def untied(objective: Objective) -> Ranked:
    """An objective with no tie-break of its own: ties go to the mod names (G16)."""
    return lambda lo: (objective(lo), 0.0)


def max_objective(data: GameData, enemies: Sequence[Enemy] = ()) -> Objective:
    """`enemies` unused: Max hits a neutral target (G80), no armor or shields to change."""
    ref = data.reference_head
    head = Head(ref.multiplier, critical=ref.critical)
    return lambda lo: max_score(lo, head, data.status_rules)


def combat_objective(data: GameData, faction: str | None = None) -> Objective:
    """1 / combat cost (higher is better) over every representative enemy, or `faction`'s."""
    ranked = combat_ranked(data, faction)
    return lambda lo: ranked(lo)[0]


def combat_ranked(data: GameData, faction: str | None = None) -> Ranked:
    enemies = [e for e in data.enemies if faction is None or e.faction == faction]
    if not enemies:
        raise ValueError(f"no representative enemies for {faction!r}")
    return enemies_ranked(data, enemies)


def enemies_objective(data: GameData, enemies: Sequence[Enemy]) -> Objective:
    """1 / combat cost over exactly `enemies`."""
    ranked = enemies_ranked(data, enemies)
    return lambda lo: ranked(lo)[0]


def enemies_ranked(data: GameData, enemies: Sequence[Enemy]) -> Ranked:
    """1 / combat cost; equal costs (kill times move in whole shots) go to the build that
    deals more damage at the killing events (G32)."""
    fought = list(enemies)
    horizon = Horizon()  # early stop: same outcomes, less timeline made

    def ranked(lo: Loadout) -> tuple[float, float]:
        c = combat_of(data, lo, fought, horizon)
        return 1 / c.score, c.overkill

    return ranked


def combat_of(
    data: GameData, lo: Loadout, enemies: list[Enemy], horizon: Horizon | None = None
) -> Combat:
    """The combat score's fights: over a crowd, one target on Single-target data (G100)."""
    if data.single_target:
        return combat(lo, enemies, data.factions, data.status_rules, horizon)
    return crowd_combat(lo, enemies, data.factions, data.status_rules, horizon)


def primer_objective(data: GameData, enemies: Sequence[Enemy] | None = None) -> Objective:
    """Extra follow-up damage the build's burst gives primed enemies (G49)."""
    fought = list(data.enemies if enemies is None else enemies)
    return lambda lo: primed(lo, fought, data.status_rules).score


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


PRIMARY = (DamageType.HEAT, DamageType.COLD, DamageType.TOXIN, DamageType.ELECTRICITY)


def element_starts(mods: Sequence[Mod]) -> list[list[Mod]]:
    """The strongest plain element mod of each primary element, in every combination, most
    elements first: a primer gains from a combined element (Viral) only once both halves
    are on, which one-mod moves cannot reach (G49)."""
    best: dict[DamageType, Mod] = {}
    for m in sorted(mods, key=lambda m: m.unique_name):
        if len(m.effects.effects) != 1:
            continue
        e = m.effects.effects[0]
        if e.stat != Stat.ELEMENT or e.damage_type not in PRIMARY:
            continue
        held = best.get(e.damage_type)
        if held is None or e.value > held.effects.effects[0].value:
            best[e.damage_type] = m
    kinds = [t for t in PRIMARY if t in best]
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
    out = [arcane_options(data, weapon)]
    incarnon = data.incarnon_by_id.get(weapon.unique_name)
    all_perks = incarnon.perks if incarnon else []
    for tier in sorted({p.tier for p in all_perks}):
        perks = [p for p in all_perks if p.tier == tier and counted(p.effects)]
        out.append([None, *perks])
    return out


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
    arcane = picks[0] if picks else None
    return loadout(
        weapon,
        mods,
        bonus,
        data.incarnon_by_id.get(weapon.unique_name),
        [p.name for p in picks[1:] if isinstance(p, Perk)],
        arcane=arcane if isinstance(arcane, Arcane) else None,
        sets=data.set_by_id,
        exilus=exilus,
    )


def _search(
    data: GameData,
    weapon: Weapon,
    mods: Sequence[Mod],
    objective: Ranked,
    bonus: DamageType | None,
    budget: int,
    starts: Sequence[Sequence[Mod]] = (),
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
) -> Result:
    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        return scored(data, weapon, objective, regular, exilus, picks, bonus)

    return settle(mods, score, budget, choices(data, weapon), starts, kept, seeds)


def scored(
    data: GameData,
    weapon: Weapon,
    objective: Ranked,
    regular: list[Mod],
    exilus: Mod | None,
    picks: Sequence[Option],
    bonus: DamageType | None,
) -> tuple[float, float]:
    """One build in slot order; over capacity with any forma (Q6) scores 0, never chosen."""
    if not forma.fits(weapon, regular, exilus):
        return 0.0, 0.0
    return objective(build_loadout(data, weapon, regular, exilus, picks, bonus))


def _bane(m: Mod) -> bool:
    return any(e.stat == Stat.FACTION_DAMAGE for e in m.effects.effects)


def _allowed(m: Mod, banes: set[Faction | None]) -> bool:
    return not _bane(m) or all(
        e.faction in banes for e in m.effects.effects if e.stat == Stat.FACTION_DAMAGE
    )

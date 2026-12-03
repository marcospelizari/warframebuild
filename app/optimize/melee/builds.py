"""Every searched build of one melee weapon (PLAN G96): the melee search entry point.

Modes: `normal` for every weapon but glaives, `slam` beside it for slam-oriented weapons,
`throw` for glaives only. Each mode: Recommended (every enemy, no faction mods), one build
per faction and Single-target (Recommended without Galvanized kill stacks, G100). Pool:
fitting, fully modelled melee mods (a faction's damage mod only in that faction's build),
exilus, melee arcanes; Incarnon weapons always in form, one perk per EVO tier
(`melee.incarnon`, G99); no stance. Builds over capacity with any forma
score 0 (never chosen). Capacity = 2 x max rank; unknown slot polarities are solved as none
and flagged.

Kuva/Tenet/Coda melee: every element's Recommended is searched per mode; the best one's
element gets the faction and Single-target builds; an exact tie keeps the previous release's
element 1, else the listed order (G141, as guns).
"""

from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from app.domain.damage.damage_type import DamageType
from app.domain.mods.polarity import Layout
from app.gamedata.builds import SearchedBuild
from app.gamedata.enemies import Enemy
from app.gamedata.melee import builds as stored_melee
from app.gamedata.melee.builds import NORMAL, SLAM, THROW, MeleeMode
from app.gamedata.melee.rules import MeleeRules
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Arcane, Effects, Mod, ModSet
from app.gamedata.store import GameData
from app.optimize.fight.combat import Combat, Horizon
from app.optimize.melee.combat import melee_combat
from app.optimize.melee.incarnon import form_entries, perk_options
from app.optimize.melee.loadout import MeleeLoadout, melee_loadout
from app.optimize.melee.slam import SlamLoadout, slam_combat, slam_loadout
from app.optimize.melee.throw import ThrowLoadout, throw_combat, throw_loadout
from app.optimize.scoring import forma
from app.optimize.scoring.driver import (
    Fought,
    Rank,
    cost_ranked,
    drive,
    enemies_for,
    search_build,
    split_picks,
)
from app.optimize.scoring.gate import searched
from app.optimize.scoring.searches import arcane_options, combat_mods
from app.optimize.scoring.single_target import single_target
from app.optimize.scoring.variants import ElementResult, elements, ranked
from app.optimize.search import MAX_EVALUATIONS, Option, Result, rounded

MeleeShooter = MeleeLoadout | SlamLoadout | ThrowLoadout


def modes(weapon: MeleeWeapon) -> list[MeleeMode]:
    if weapon.throw is not None:
        return [THROW]
    return [NORMAL, SLAM] if weapon.slam else [NORMAL]


@dataclass(frozen=True)
class MeleeSearch:
    """One search. faction None: Recommended (every enemy); `single_target`: on the data
    without Galvanized kill stacks (G100)."""

    mode: MeleeMode
    bonus: DamageType | None
    faction: str | None = None
    single_target: bool = False


@dataclass(frozen=True)
class MeleeBuild:
    search: MeleeSearch
    result: Result  # score = 1 / melee score (higher is better)
    forma: Layout | None  # fewest forma; None: no layout fits
    polarities_unknown: bool  # the module lists none: solved as no built-in polarity


@dataclass(frozen=True)
class MeleeBuilds:
    weapon: str  # uniqueName
    slug: str
    builds: list[MeleeBuild]  # per mode: Recommended, the factions in order, Single-target
    elements: dict[
        MeleeMode, list[tuple[DamageType, Result]]
    ]  # Recommended per element, best first


Plan = Generator[list[MeleeSearch], list[MeleeBuild], MeleeBuilds]


def stored(found: MeleeBuilds) -> stored_melee.MeleeWeaponBuilds:
    """The builds as written to the release (`melee/<slug>.json`)."""

    def build(b: MeleeBuild) -> stored_melee.MeleeBuild:
        r = b.result
        arcane, perks = split_picks(r.picks)
        return stored_melee.MeleeBuild(
            mode=b.search.mode,
            faction=b.search.faction,
            single_target=b.search.single_target,
            element=b.search.bonus,
            mods=[m.unique_name for m in r.mods],
            exilus=r.exilus.unique_name if r.exilus else None,
            arcane=arcane.unique_name if arcane else None,
            perks=[p.name for p in perks],
            score=rounded(r.score),
            status=r.status,
            evaluations=r.evaluations,
            forma=forma.stored_forma(b.forma),
            budget_capped=r.budget_capped,
        )

    rows = [
        stored_melee.MeleeElementRow(
            mode=mode, element=e, rank=i + 1, searched=rounded(r.score), recommended=searched(r)
        )
        for mode, ranked_ in found.elements.items()
        for i, (e, r) in enumerate(ranked_)
    ]
    return stored_melee.MeleeWeaponBuilds(
        weapon=found.weapon,
        slug=found.slug,
        polarities_unknown=any(b.polarities_unknown for b in found.builds),
        builds=[build(b) for b in found.builds],
        elements=rows,
    )


def weapon_builds(
    data: GameData,
    weapon: MeleeWeapon,
    budget: int = MAX_EVALUATIONS,
    previous: Mapping[MeleeMode, DamageType] | None = None,
) -> MeleeBuilds:
    """The plan run in this process; a parallel runner answers the same batches."""
    return drive(plan(data, weapon, previous), lambda t: run(data, weapon, t, budget))


def plan(
    data: GameData, weapon: MeleeWeapon, previous: Mapping[MeleeMode, DamageType] | None = None
) -> Plan:
    """Batches of independent searches; each batch is answered in order. `previous`: the
    previous release's element 1 per mode, kept on an exact tie (G141)."""
    factions = sorted({e.faction for e in data.enemies})
    rolls: list[DamageType | None] = list(elements(weapon)) or [None]
    first = [MeleeSearch(m, e) for m in modes(weapon) for e in rolls]
    recs = yield first
    tops: dict[MeleeMode, MeleeBuild] = {}
    rows: dict[MeleeMode, list[tuple[DamageType, Result]]] = {}
    for mode in modes(weapon):
        found = [b for b in recs if b.search.mode == mode]
        if rolls == [None]:
            tops[mode] = found[0]
            continue
        by = {b.search.bonus: b for b in found}
        found_ = [ElementResult(e, b.result) for e, b in by.items() if e is not None]
        order = ranked(weapon, found_, (previous or {}).get(mode))
        tops[mode] = by[order[0].element]
        rows[mode] = [(r.element, r.recommended) for r in order]
    rest = yield [
        MeleeSearch(m, tops[m].search.bonus, f, single_target=f is None)
        for m in modes(weapon)
        for f in [*factions, None]
    ]
    builds: list[MeleeBuild] = []
    for mode in modes(weapon):
        builds += [tops[mode], *(b for b in rest if b.search.mode == mode)]
    return MeleeBuilds(weapon.unique_name, weapon.slug, builds, rows)


def run(
    data: GameData,
    weapon: MeleeWeapon,
    task: MeleeSearch,
    budget: int,
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
) -> MeleeBuild:
    """One search and its forma layout; `kept`: a stored build for the result gate (G108);
    `seeds`: builds the search climbs from first (G119)."""
    if task.single_target:
        data = single_target(data)
    objective = melee_ranked(data, enemies_for(data, task.faction))

    def score(regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]) -> Rank:
        return objective(build_loadout(data, weapon, task.mode, regular, exilus, picks, task.bonus))

    mods = combat_mods(data, weapon, task.faction)
    slots = [arcane_options(data, weapon), *perk_options(weapon)]
    found = search_build(weapon, mods, score, budget, slots, (), kept, seeds)
    layout = forma.forma_layout(weapon, found.mods, found.exilus)
    return MeleeBuild(task, found, layout, weapon.polarities is None)


def build_loadout(
    data: GameData,
    weapon: MeleeWeapon,
    mode: MeleeMode,
    mods: list[Mod],
    exilus: Mod | None,
    picks: Sequence[Option],
    bonus: DamageType | None = None,
) -> MeleeShooter:
    """The loadout of a searched build; choice slots: the arcane, then one perk per EVO tier."""
    arcane, perks = split_picks(picks)
    form = form_entries(weapon, perks)
    return _LOADOUTS[mode](
        weapon, mods, data.melee_rules, bonus, arcane, data.set_by_id, exilus, form
    )


def _normal(
    weapon: MeleeWeapon,
    mods: Sequence[Mod],
    rules: MeleeRules,
    bonus: DamageType | None = None,
    arcane: Arcane | None = None,
    sets: Mapping[str, ModSet] | None = None,
    exilus: Mod | None = None,
    form: Sequence[tuple[str, Effects]] = (),
) -> MeleeShooter:
    return melee_loadout(
        weapon,
        mods,
        bonus,
        arcane,
        sets,
        exilus,
        combo=rules.combo.max_multiplier,
        arcanes=rules.arcanes,
        incarnon=form,
    )


Loadout = Callable[
    [
        MeleeWeapon,
        Sequence[Mod],
        MeleeRules,
        DamageType | None,
        Arcane | None,
        Mapping[str, ModSet] | None,
        Mod | None,
        Sequence[tuple[str, Effects]],
    ],
    MeleeShooter,
]
_LOADOUTS: dict[MeleeMode, Loadout] = {
    NORMAL: _normal,
    SLAM: slam_loadout,
    THROW: throw_loadout,
}


class Scored(Fought, Protocol):
    @property
    def single(self) -> Combat: ...


def melee_ranked(data: GameData, enemies: Sequence[Enemy]) -> Callable[[MeleeShooter], Rank]:
    """1 / melee score over `enemies`; ties go to the target's overkill (G32)."""
    fought, horizon, spread = list(enemies), Horizon(), Horizon()
    return cost_ranked(lambda lo: melee_score(data, lo, fought, horizon, spread), _overkill)


def _overkill(c: Scored) -> float:
    return c.single.overkill


def melee_score(
    data: GameData,
    lo: MeleeShooter,
    enemies: list[Enemy],
    horizon: Horizon | None = None,
    spread: Horizon | None = None,
) -> Scored:
    """The mode's combat: crowd and per-enemy score of a normal, slam or throw loadout;
    `spread`: the early-stop state of the Melee Influence spread-only fights."""
    args = (enemies, data.factions, data.status_rules, horizon)
    if isinstance(lo, ThrowLoadout):
        return throw_combat(lo, *args)
    if isinstance(lo, SlamLoadout):
        return slam_combat(lo, *args)
    return melee_combat(lo, *args, spread)

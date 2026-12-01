"""Every searched build of one melee weapon (PLAN G96): the melee search entry point.

Modes: `normal` for every weapon but glaives, `slam` beside it for slam-oriented weapons,
`throw` for glaives only. Each mode: Recommended (every enemy, no faction mods), one build
per faction and Single-target (Recommended without Galvanized kill stacks, G100). Pool:
fitting, fully modelled melee mods (a faction's damage mod only in that faction's build),
exilus, melee arcanes; Incarnon weapons always in form, one perk per EVO tier
(`melee_incarnon`, G99); no stance. Builds over capacity with any forma
score 0 (never chosen). Capacity = 2 x max rank; unknown slot polarities are solved as none
and flagged.

Kuva/Tenet/Coda melee: every element's Recommended is searched per mode; the best one's
element (ties in the listed order, as guns) gets the faction and Single-target builds.
"""

from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from typing import Protocol

from app.domain.effects import DamageType
from app.domain.polarity import Layout, capacity, solve
from app.gamedata import melee_builds as stored_melee
from app.gamedata.builds import SearchedBuild
from app.gamedata.enemies import Enemy
from app.gamedata.melee import MeleeWeapon
from app.gamedata.models import Arcane, Mod, Perk
from app.gamedata.store import GameData
from app.optimize import forma
from app.optimize.combat import Combat, Horizon
from app.optimize.gate import searched, settle
from app.optimize.melee_combat import melee_combat
from app.optimize.melee_incarnon import form_entries, perk_options
from app.optimize.melee_loadout import MeleeLoadout, melee_loadout
from app.optimize.melee_slam import SlamLoadout, slam_combat, slam_loadout
from app.optimize.melee_throw import ThrowLoadout, throw_combat, throw_loadout
from app.optimize.scoring import arcane_options, combat_mods
from app.optimize.search import MAX_EVALUATIONS, Option, Result, rounded
from app.optimize.single_target import single_target
from app.optimize.variants import Ranked, elements, ranked

Mode = stored_melee.MeleeMode
MeleeShooter = MeleeLoadout | SlamLoadout | ThrowLoadout


def modes(weapon: MeleeWeapon) -> list[Mode]:
    if weapon.throw is not None:
        return ["throw"]
    return ["normal", "slam"] if weapon.slam else ["normal"]


@dataclass(frozen=True)
class MeleeSearch:
    """One search. faction None: Recommended (every enemy); `single_target`: on the data
    without Galvanized kill stacks (G100)."""

    mode: Mode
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
    elements: dict[Mode, list[tuple[DamageType, Result]]]  # Recommended per element, best first


Plan = Generator[list[MeleeSearch], list[MeleeBuild], MeleeBuilds]


def stored(found: MeleeBuilds) -> stored_melee.MeleeWeaponBuilds:
    """The builds as written to the release (`melee/<slug>.json`)."""

    def build(b: MeleeBuild) -> stored_melee.MeleeBuild:
        r = b.result
        arcane = r.picks[0] if r.picks and isinstance(r.picks[0], Arcane) else None
        return stored_melee.MeleeBuild(
            mode=b.search.mode,
            faction=b.search.faction,
            single_target=b.search.single_target,
            element=b.search.bonus,
            mods=[m.unique_name for m in r.mods],
            exilus=r.exilus.unique_name if r.exilus else None,
            arcane=arcane.unique_name if arcane else None,
            perks=[p.name for p in r.picks[1:] if isinstance(p, Perk)],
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
    data: GameData, weapon: MeleeWeapon, budget: int = MAX_EVALUATIONS
) -> MeleeBuilds:
    """The plan run in this process; a parallel runner answers the same batches."""
    steps = plan(data, weapon)
    batch = next(steps)
    while True:
        try:
            batch = steps.send([run(data, weapon, t, budget) for t in batch])
        except StopIteration as stop:
            done: MeleeBuilds = stop.value
            return done


def plan(data: GameData, weapon: MeleeWeapon) -> Plan:
    """Batches of independent searches; each batch is answered in order."""
    factions = sorted({e.faction for e in data.enemies})
    rolls: list[DamageType | None] = list(elements(weapon)) or [None]
    first = [MeleeSearch(m, e) for m in modes(weapon) for e in rolls]
    recs = yield first
    tops: dict[Mode, MeleeBuild] = {}
    rows: dict[Mode, list[tuple[DamageType, Result]]] = {}
    for mode in modes(weapon):
        found = [b for b in recs if b.search.mode == mode]
        if rolls == [None]:
            tops[mode] = found[0]
            continue
        by = {b.search.bonus: b for b in found}
        order = ranked(weapon, [Ranked(e, b.result) for e, b in by.items() if e is not None])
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
    enemies = [e for e in data.enemies if task.faction is None or e.faction == task.faction]
    if not enemies:
        raise ValueError(f"no representative enemies for {task.faction!r}")
    objective = melee_ranked(data, enemies)

    def score(regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]) -> Rank:
        if not forma.fits(weapon, regular, exilus):
            return 0.0, 0.0
        return objective(build_loadout(data, weapon, task.mode, regular, exilus, picks, task.bonus))

    mods = combat_mods(data, weapon, task.faction)
    slots = [arcane_options(data, weapon), *perk_options(weapon)]
    found = settle(mods, score, budget, slots, (), kept, seeds)
    return MeleeBuild(
        task, found, melee_forma(weapon, found.mods, found.exilus), weapon.polarities is None
    )


def build_loadout(
    data: GameData,
    weapon: MeleeWeapon,
    mode: Mode,
    mods: list[Mod],
    exilus: Mod | None,
    picks: Sequence[Option],
    bonus: DamageType | None = None,
) -> MeleeShooter:
    """The loadout of a searched build; choice slots: the arcane, then one perk per EVO tier."""
    arcane = picks[0] if picks and isinstance(picks[0], Arcane) else None
    form = form_entries(weapon, [p for p in picks[1:] if isinstance(p, Perk)])
    rules, sets = data.melee_rules, data.set_by_id
    if mode == "throw":
        return throw_loadout(weapon, mods, rules, bonus, arcane, sets, exilus, form)
    if mode == "slam":
        return slam_loadout(weapon, mods, rules, bonus, arcane, sets, exilus, form)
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


Rank = tuple[float, float]


class Scored(Protocol):
    @property
    def single(self) -> Combat: ...

    @property
    def score(self) -> float: ...


def melee_ranked(data: GameData, enemies: Sequence[Enemy]) -> Callable[[MeleeShooter], Rank]:
    """1 / melee score over `enemies`; ties go to more damage at the killing events (G32)."""
    fought, horizon, spread = list(enemies), Horizon(), Horizon()

    def ranked_(lo: MeleeShooter) -> Rank:
        c = melee_score(data, lo, fought, horizon, spread)
        return 1 / c.score, c.single.overkill

    return ranked_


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


def melee_forma(weapon: MeleeWeapon, mods: Sequence[Mod], exilus: Mod | None) -> Layout | None:
    """Fewest forma that fit; unknown built-in polarities count as none."""
    return solve(
        [forma.piece(m) for m in mods],
        forma.piece(exilus) if exilus else None,
        weapon.polarities or [],
        weapon.exilus_polarity,
        capacity(weapon.max_rank),
    )

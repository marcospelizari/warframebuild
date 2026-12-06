"""Every precomputed build of one gun (PLAN G15, G85, G35, C6, G84, G100, G118).

Guns without a progenitor bonus get one variant: Max, Recommended, Single-target and one build
per faction. Kuva/Tenet/Coda guns: element 1 gets all of them, element 2 Max, Recommended and
Single-target, and its faction builds are element 1's with the element swapped (`what_if`,
not optimized). Single-target: Recommended searched without Galvanized kill stacks. Frame:
element 1's Recommended searched with Warframe-state perk effects met, only for guns with one.
"""

from collections.abc import Generator, Hashable

from app.domain.damage.damage_type import DamageType
from app.gamedata.builds import Build, ElementRow, RivenAdvice, Variant, WeaponBuilds
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.build_tasks import Found, RivenTask, Search, SearchKind, Swap, Task, WhatIf, run
from app.optimize.scoring.driver import drive
from app.optimize.scoring.frame_build import frame_conditions
from app.optimize.scoring.gate import searched
from app.optimize.scoring.variants import OPTIMIZED, ElementResult, elements, ranked
from app.optimize.search import MAX_EVALUATIONS, Result, rounded

Plan = Generator[list[Task], list[Found], WeaponBuilds]
Key = Hashable  # names a task in its batch: a constant or (kind, element/faction)
REC, MAX, PRIMER, SINGLE, FRAME, RIVEN = "rec", "max", "primer", "single", "frame", "riven"
MAX_2, PRIMER_2, SINGLE_2 = "max 2", "primer 2", "single 2"  # element 2's
FACTION, WHAT_IF, SWAP = "faction", "what if", "swap"


def _batch(tasks: dict[Key, Task]) -> Generator[list[Task], list[Found], dict[Key, Found]]:
    """Runs `tasks` as one batch; answers by the same keys."""
    found = yield list(tasks.values())
    return dict(zip(tasks, found, strict=True))


def weapon_builds(
    data: GameData,
    weapon: Weapon,
    budget: int = MAX_EVALUATIONS,
    rivens: bool = False,
    previous: DamageType | None = None,
) -> WeaponBuilds:
    """The plan run in this process; build-all runs the same tasks in parallel."""
    return drive(plan(data, weapon, rivens, previous), lambda t: run(data, weapon, t, budget))


def plan(
    data: GameData, weapon: Weapon, rivens: bool = False, previous: DamageType | None = None
) -> Plan:
    """The gun's builds as batches of independent tasks; each batch is answered in order.
    Evaluations happen only in `run`, so where the tasks run does not change the builds.
    `rivens`: riven advice beside element 1's Recommended (G95, off by default); `previous`:
    the previous release's element 1, kept on an exact tie (G141)."""
    factions = _factions(data)
    rolls = elements(weapon)
    framed = bool(frame_conditions(data, weapon))
    if not rolls:
        got = yield from _batch(
            {
                REC: Search(SearchKind.COMBAT, None),
                MAX: Search(SearchKind.MAX, None),
                PRIMER: Search(SearchKind.PRIMER, None),
                SINGLE: Search(SearchKind.COMBAT, None, single_target=True),
                **{(FACTION, f): Search(SearchKind.COMBAT, None, f) for f in factions},
                **({FRAME: Search(SearchKind.COMBAT, None, frame=True)} if framed else {}),
            }
        )
        by = {f: got[FACTION, f] for f in factions}
        advice: dict[Key, RivenAdvice | None] = {REC: None, SINGLE: None}
        if rivens:
            told = yield from _batch(
                {
                    REC: RivenTask(_result(got[REC]), None),
                    SINGLE: RivenTask(_result(got[SINGLE]), None, single_target=True),
                }
            )
            advice = {k: f.riven for k, f in told.items()}
        variant = _variant(None, got[MAX], got[REC], by, got[PRIMER], advice[REC])
        single = _single(variant, got[SINGLE], advice[SINGLE])
        return _stored(weapon, [_frame(single, got.get(FRAME))])

    found = yield [Search(SearchKind.COMBAT, e) for e in rolls]
    recs = {e: f for e, f in zip(rolls, found, strict=True)}
    order = ranked(weapon, [ElementResult(e, _result(recs[e])) for e in rolls], previous)
    top = order[0].element
    second = order[1].element if len(order) > 1 else None
    done = yield from _batch(
        {
            MAX: Search(SearchKind.MAX, top),
            PRIMER: Search(SearchKind.PRIMER, top),
            **{(FACTION, f): Search(SearchKind.COMBAT, top, f) for f in factions},
            SINGLE: Search(SearchKind.COMBAT, top, single_target=True),
            **(
                {
                    SINGLE_2: Search(SearchKind.COMBAT, second, single_target=True),
                    MAX_2: Search(SearchKind.MAX, second),
                    PRIMER_2: Search(SearchKind.PRIMER, second),
                }
                if second
                else {}
            ),
            **({FRAME: Search(SearchKind.COMBAT, top, frame=True)} if framed else {}),
            **({RIVEN: RivenTask(_result(recs[top]), top)} if rivens else {}),
        }
    )
    by = {f: done[FACTION, f] for f in factions}
    base = _result(recs[top])
    last = yield from _batch(
        {
            **{(WHAT_IF, r.element): WhatIf(base, r.element) for r in order},
            **(
                {(SWAP, f): Swap(_result(by[f]), top, second, f) for f in factions}
                if second
                else {}
            ),
            **(
                {RIVEN: RivenTask(_result(done[SINGLE]), top, single_target=True)} if rivens else {}
            ),
        }
    )
    riven = done[RIVEN].riven if rivens else None
    variant = _variant(top, done[MAX], recs[top], by, done[PRIMER], riven)
    single = _single(variant, done[SINGLE], last[RIVEN].riven if rivens else None)
    variants = [_frame(single, done.get(FRAME))]
    if second:
        swapped = {f: _build_of(last[SWAP, f]) for f in factions}
        variants.append(
            Variant(
                element=second,
                max=_build_of(done[MAX_2]),
                recommended=_build_of(recs[second]),
                factions=swapped,
                denominators=_denominators(swapped),
                primer=_build_of(done[PRIMER_2]),
                primer_numbers=done[PRIMER_2].primer,
                single_target=_build_of(done[SINGLE_2]),
            )
        )
    rows = [
        ElementRow(
            element=r.element,
            rank=i + 1,
            searched=rounded(r.recommended.score),
            what_if=_value(x),
            optimized=i < OPTIMIZED,
            recommended=searched(r.recommended),
        )
        for i, (r, x) in enumerate((r, last[WHAT_IF, r.element]) for r in order)
    ]
    return _stored(weapon, variants, rows)


def _result(f: Found) -> Result:
    assert f.result is not None
    return f.result


def _value(f: Found) -> float:
    assert f.value is not None
    return f.value


def _build_of(f: Found) -> Build:
    assert f.build is not None
    return f.build


def _variant(
    bonus: DamageType | None,
    top_max: Found,
    rec: Found,
    by: dict[str, Found],
    primer: Found,
    riven: RivenAdvice | None,
) -> Variant:
    by_faction = {f: _build_of(x) for f, x in by.items()}
    return Variant(
        element=bonus,
        max=_build_of(top_max),
        recommended=_build_of(rec),
        factions=by_faction,
        denominators=_denominators(by_faction),
        primer=_build_of(primer),
        primer_numbers=primer.primer,
        riven=riven,
    )


def _single(v: Variant, single: Found, riven: RivenAdvice | None) -> Variant:
    return v.model_copy(update={"single_target": _build_of(single), "single_target_riven": riven})


def _frame(v: Variant, frame: Found | None) -> Variant:
    return v.model_copy(update={"frame": _build_of(frame)}) if frame else v


def _stored(
    weapon: Weapon, variants: list[Variant], rows: list[ElementRow] | None = None
) -> WeaponBuilds:
    return WeaponBuilds(
        weapon=weapon.unique_name, slug=weapon.slug, variants=variants, elements=rows or []
    )


def _factions(data: GameData) -> list[str]:
    return sorted({e.faction for e in data.enemies})


def _denominators(by_faction: dict[str, Build]) -> dict[str, float]:
    return {enemy: cost for b in by_faction.values() for enemy, cost in b.costs.items()}

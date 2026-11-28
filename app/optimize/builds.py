"""Every precomputed build of one gun (PLAN G15, G85, G35, C6, G84, G100, G118).

Guns without a progenitor bonus get one variant: Max, Recommended, Single-target and one build
per faction. Kuva/Tenet/Coda guns: element 1 gets all of them, element 2 Max, Recommended and
Single-target, and its faction builds are element 1's with the element swapped (`what_if`,
not optimized). Single-target: Recommended searched without Galvanized kill stacks. Frame:
element 1's Recommended searched with Warframe-state perk effects met, only for guns with one.
"""

from collections.abc import Generator

from app.domain.effects import DamageType
from app.gamedata.builds import Build, ElementRow, RivenAdvice, Variant, WeaponBuilds
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.build_tasks import Found, RivenTask, Search, Swap, Task, WhatIf, run
from app.optimize.frame_build import frame_conditions
from app.optimize.gate import searched
from app.optimize.search import MAX_EVALUATIONS, Result, rounded
from app.optimize.variants import OPTIMIZED, Ranked, elements, ranked

Plan = Generator[list[Task], list[Found], WeaponBuilds]


def weapon_builds(
    data: GameData, weapon: Weapon, budget: int = MAX_EVALUATIONS, rivens: bool = False
) -> WeaponBuilds:
    """The plan run in this process; build-all runs the same tasks in parallel."""
    steps = plan(data, weapon, rivens)
    batch = next(steps)
    while True:
        try:
            batch = steps.send([run(data, weapon, t, budget) for t in batch])
        except StopIteration as stop:
            done: WeaponBuilds = stop.value
            return done


def plan(data: GameData, weapon: Weapon, rivens: bool = False) -> Plan:
    """The gun's builds as batches of independent tasks; each batch is answered in order.
    Evaluations happen only in `run`, so where the tasks run does not change the builds.
    `rivens`: riven advice beside element 1's Recommended (G95, off by default)."""
    factions = _factions(data)
    rolls = elements(weapon)
    framed = bool(frame_conditions(data, weapon))
    if not rolls:
        rec, plain_max, primer, single, *per_faction = yield [
            Search("combat", None),
            Search("max", None),
            Search("primer", None),
            Search("combat", None, single_target=True),
            *(Search("combat", None, f) for f in factions),
            *([Search("combat", None, frame=True)] if framed else []),
        ]
        frame = per_faction.pop() if framed else None
        by = dict(zip(factions, per_faction, strict=True))
        advice: list[RivenAdvice | None] = [None, None]
        if rivens:
            found = yield [
                RivenTask(_result(rec), None),
                RivenTask(_result(single), None, single_target=True),
            ]
            advice = [f.riven for f in found]
        variant = _variant(None, plain_max, rec, by, primer, advice[0])
        return _stored(weapon, [_frame(_single(variant, single, advice[1]), frame)])

    found = yield [Search("combat", e) for e in rolls]
    recs = {e: f for e, f in zip(rolls, found, strict=True)}
    order = ranked(weapon, [Ranked(e, _result(recs[e])) for e in rolls])
    top = order[0].element
    second = order[1].element if len(order) > 1 else None
    done = yield [
        Search("max", top),
        Search("primer", top),
        *(Search("combat", top, f) for f in factions),
        Search("combat", top, single_target=True),
        *([Search("combat", second, single_target=True)] if second else []),
        *([Search("max", second), Search("primer", second)] if second else []),
        *([Search("combat", top, frame=True)] if framed else []),
        *([RivenTask(_result(recs[top]), top)] if rivens else []),
    ]
    riven = done.pop().riven if rivens else None
    frame = done.pop() if framed else None
    top_max, top_primer = done[0], done[1]
    n = len(factions)
    by = dict(zip(factions, done[2 : 2 + n], strict=True))
    single = done[2 + n]
    base = _result(recs[top])
    swaps = [Swap(_result(by[f]), top, second, f) for f in factions] if second else []
    single_riven = [RivenTask(_result(single), top, single_target=True)] if rivens else []
    last = yield [*(WhatIf(base, r.element) for r in order), *swaps, *single_riven]
    variant = _variant(top, top_max, recs[top], by, top_primer, riven)
    variants = [_frame(_single(variant, single, last[-1].riven if rivens else None), frame)]
    if second:
        cut = len(order)
        swapped = {f: _build_of(x) for f, x in zip(factions, last[cut : cut + n], strict=True)}
        variants.append(
            Variant(
                element=second,
                max=_build_of(done[-2]),
                recommended=_build_of(recs[second]),
                factions=swapped,
                denominators=_denominators(swapped),
                primer=_build_of(done[-1]),
                primer_numbers=done[-1].primer,
                single_target=_build_of(done[3 + n]),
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
        for i, (r, x) in enumerate(zip(order, last[: len(order)], strict=True))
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

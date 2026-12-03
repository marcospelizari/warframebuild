"""Damage over time (saved Damage/Calculation, Damage Over Time)."""

import math
from collections.abc import Sequence
from typing import Annotated, NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from app.domain.damage.damage_type import DamageType


class Dot(BaseModel):
    """One DoT type: tick coefficient `C` and the first tick's delay after the proc."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    coefficient: Annotated[float, Field(gt=0)]
    first_tick_s: Annotated[float, Field(ge=0)]


def dot_seed(modded_base: float, hit_multiplier: float, faction: float = 1.0) -> float:
    """Damage seed of one proc: the attack's modded base damage (not quantized, no element
    or physical bonuses) x the multipliers of the hit that applied it (crit, body part,
    sniper combo; saved Damage_over_Time, DoT Damage Scaling) x faction."""
    return modded_base * hit_multiplier * faction


def dot_tick(
    dot: Dot,
    seeds: float,
    damage_type: DamageType,
    element_bonus: float = 0.0,
    faction: float = 1.0,
    status_damage: float = 0.0,
) -> float:
    """`(sum of seeds + 1) x C x M` (Calculation:625): Heat, Gas and same-moment Electricity
    pool their seeds into one tick (`heat_ticks`, `dot_events`), Slash and Toxin stacks tick
    separately (one seed each, :634). M = (1 + element bonus of the
    type's own mods, `element_bonuses`; none for Slash) x faction (a second time) x
    (1 + status damage)."""
    element = 1.0 if damage_type == DamageType.SLASH else 1 + element_bonus
    return (seeds + 1) * dot.coefficient * element * faction * (1 + status_damage)


def dot_ticks(dot: Dot, base_s: float, duration_bonus: float) -> int:
    """Ticks per proc over `base_s` x (1 + status duration), one per second.

    After a 1 s delay (Slash, Heat, Toxin): `floor(duration - 1) + 1` (saved
    Damage_over_Time; 6 s -> 6, Hunter Track 11.4 s -> 11 as on Hunter_Munitions). From
    0 s (Electricity, Gas): Status_Effect's table shows ticks at 0..5 s for 6 s, so
    `ceil(duration)`; the formula's `+1` would give 7 (assumption, stated)."""
    duration = base_s * (1 + duration_bonus)
    if duration <= 0:
        return 0
    if dot.first_tick_s > 0:
        return max(0, math.floor(duration - dot.first_tick_s + 1e-9) + 1)
    return math.ceil(duration - 1e-9)


class Tick(NamedTuple):
    time: float
    value: float  # seeds + 1 or its share, x the tick factor where given


class HeatProc(NamedTuple):
    """One hit's Heat procs, pooled into one burn."""

    time: float
    seeds: float  # expected seeds
    procs: float  # expected procs


def heat_ticks(
    procs: Sequence[HeatProc],
    tick_factor: float,
    life: float,
    refreshed: bool,
    until: float,
    first_tick_s: float,
) -> list[Tick]:
    """Heat's one pooled tick per second (saved Heat_Damage:66; Damage/Calculation, DoT):
    `(sum of live seeds + 1) x C x M`, from `first_tick_s` after the first proc. `procs`: one per
    hit; `tick_factor` = C x M. Each proc refreshes all
    stacks, so with `refreshed` every earlier proc stays live; otherwise each lasts `life`.
    Below one expected live proc the +1 scales with it."""
    if not procs:
        return []
    out = []
    tick = procs[0][0] + first_tick_s
    last = procs[-1][0] + life
    while tick <= min(last, until):
        live = [(s, p) for t, s, p in procs if t < tick and (refreshed or t > tick - life)]
        if live:
            seeds = math.fsum(s for s, _ in live)
            count = math.fsum(p for _, p in live)
            out.append(Tick(tick, (seeds + min(1.0, count)) * tick_factor))
        tick += 1.0
    return out


class DotProc(NamedTuple):
    """One hit's procs of an unpooled DoT type."""

    time: float
    seeds: float  # expected seeds x C x M
    procs: float  # expected procs
    factor: float  # expected procs x C x M
    ticks: int  # ticks per proc


def dot_events(
    procs: Sequence[DotProc], first_tick_s: float, eps: float, shared: bool, one_clock: bool
) -> list[Tick]:
    """(time, damage) of an unpooled DoT's ticks, `(seeds + 1) x C x M` (Calculation:625), each
    proc's `ticks` once a second from `first_tick_s` after it. Slash and Toxin stacks tick
    apart, each with its +1 (:634). `shared` (Gas, Electricity): same-moment contributions
    (closer than `eps`) are one tick with one +1 (:631, :633), below one expected proc scaled
    by it, at the procs' mean C x M. `one_clock` (Gas): a proc joins the cloud's next tick
    (:631; Gas_Damage:20, :44); the clock restarts at a proc that finds no tick left
    (assumption: the cloud's own timer is not modelled)."""
    groups: dict[int, list[float]] = {}  # moment -> [time, seeds, procs, procs x C x M]
    out: list[Tick] = []
    start, end = 0.0, -math.inf  # the cloud's clock start and its last pending tick
    for t, seeds, p, factor, n in sorted(procs, key=lambda x: x[0]):
        first = t + first_tick_s
        if one_clock:
            start = first if first > end + eps else start
            first = start + math.ceil(first - start - eps)
            end = max(end, first + n - 1)
        for at in (first + j for j in range(n)):
            if not shared:
                out.append(Tick(at, seeds + factor))
                continue
            g = groups.setdefault(round(at / eps), [at, 0.0, 0.0, 0.0])
            g[1], g[2], g[3] = g[1] + seeds, g[2] + p, g[3] + factor
    for at, seeds, count, factor in (groups[k] for k in sorted(groups)):
        if count > 0:
            out.append(Tick(at, seeds + min(1.0, count) * factor / count))
    return out

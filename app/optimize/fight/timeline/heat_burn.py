"""Heat on a target: when burns start and the armor they strip (saved Heat_Damage:79-81),
and the pooled tick, over one timeline or the stretches of an Incarnon gun's fight in either
form (`timeline.cycle`), which keep one burn: every proc refreshes all stacks
(Heat_Damage:66), the longest status duration is used (:72) and the first proc's modifiers
stay (:67)."""

import math
from bisect import bisect_left
from dataclasses import dataclass
from itertools import accumulate, pairwise
from typing import NamedTuple

from app.domain.status.debuffs import HeatStrip
from app.domain.status.dot import HeatProc, Tick, heat_ticks


class HeatHit(NamedTuple):
    """One hit's Heat procs on the target."""

    time: float
    seeds: float  # expected seeds
    procs: float  # expected procs
    tick_factor: float  # C x M of its tick


Heat = list[HeatHit]


@dataclass(frozen=True)
class Burns:
    sparse: bool  # procs further apart than a burn lasts
    starts: list[float]  # when a burn starts
    end_of_shots: float  # last shot time
    life: float  # s, one burn
    duration: float  # status duration factor
    first: float | None = None  # first shot with Heat procs; None = none


def burns(times: list[float], p: float, life: float, duration: float) -> Burns:
    """A burn starts at the shot where expected Heat procs reach one; when sparse, also at
    each later shot that reaches the next one."""
    if not p or not times:
        return Burns(False, [], 0.0, life, duration)
    gap = (times[1] - times[0]) / p if len(times) > 1 else life
    landed = [i for i in range(len(times)) if _whole((i + 1) * p) > _whole(i * p)]
    sparse = gap > life
    starts = [times[i] for i in (landed if sparse else landed[:1])]
    return Burns(sparse, starts, times[-1], life, duration, times[0])


def burns_by_shot(times: list[float], procs: list[float], life: float, duration: float) -> Burns:
    """`burns` with each shot's own expected Heat procs; sparse by the last shot's."""
    lit = [i for i, p in enumerate(procs) if p]
    if not lit or not times:
        return Burns(False, [], 0.0, life, duration)
    cum = list(accumulate(procs, initial=0.0))
    gap = (times[1] - times[0]) / procs[-1] if len(times) > 1 and procs[-1] else math.inf
    landed = [i for i in range(len(times)) if _whole(cum[i + 1]) > _whole(cum[i])]
    sparse = gap > life
    starts = [times[i] for i in (landed if sparse else landed[:1])]
    return Burns(sparse, starts, times[-1], life, duration, times[lit[0]])


def joined(form: Burns, normal: Burns) -> Burns:
    """A stretch's burns after the one before it (`form`) in the other form: one burn from
    the earlier start when both stretches' procs come often enough to keep it going and the
    later one's first lands before the earlier burn ends."""
    life, duration = max(form.life, normal.life), max(form.duration, normal.duration)
    if not form.starts or form.sparse or normal.first is None or normal.sparse:
        return normal
    if normal.first - form.end_of_shots > life:
        return normal
    return Burns(False, form.starts[:1], normal.end_of_shots, life, duration)


@dataclass(frozen=True)
class HeatHits:
    heat: Heat  # one timeline's Heat procs
    times: list[float]  # its shots
    life: float  # s, one burn


def pooled_ticks(parts: list[HeatHits], first_tick_s: float, until: float) -> list[Tick]:
    """Heat's pooled ticks over one timeline, or a form and the normal form after it."""
    lit = [h for h in parts if h.heat]
    if not lit:
        return []
    procs = [HeatProc(x.time, x.seeds, x.procs) for h in lit for x in h.heat]
    life = max(h.life for h in lit)
    refreshed = all(_refreshed(h) for h in lit) and all(
        b.heat[0].time - a.heat[-1].time <= life for a, b in pairwise(lit)
    )
    return heat_ticks(procs, lit[0].heat[0].tick_factor, life, refreshed, until, first_tick_s)


def _refreshed(h: HeatHits) -> bool:
    """Expected Heat procs closer together than the burn keep it going."""
    per_shot = math.fsum(x.procs for x in h.heat if x.time == h.heat[0].time)
    gap = (h.times[1] - h.times[0]) / per_shot if len(h.times) > 1 else h.life
    return gap <= h.life


def strip_at(b: Burns, strips: HeatStrip, t: float) -> float:
    """Heat's armor strip at `t`: ramps up from the burn's start, holds while it burns,
    returns once it ends; a sparse proc starts a new burn, which never gives back armor the
    last one still strips."""
    n = bisect_left(b.starts, t)  # burns started strictly before `t`
    return max((_burn(b, strips, i, t) for i in range(max(0, n - 2), n)), default=0.0)


def _burn(b: Burns, strips: HeatStrip, i: int, t: float) -> float:
    burning = b.starts[i]
    end = (burning if b.sparse else b.end_of_shots) + b.life
    if t <= end:
        return strips.strip(t - burning, b.duration - 1)
    return strips.after_burn(strips.strip(end - burning, b.duration - 1), t - end)


def _whole(expected: float) -> int:
    """Whole expected procs so far (float sums land just under an integer)."""
    return math.floor(expected + 1e-9)

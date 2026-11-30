"""When Heat burns start on a target and the armor they strip (saved Heat_Damage:81), from
one timeline's shot times and expected Heat procs per shot."""

import math
from bisect import bisect_left
from dataclasses import dataclass

from app.domain.debuffs import HeatStrip


@dataclass(frozen=True)
class Burns:
    sparse: bool  # procs further apart than a burn lasts
    starts: list[float]  # when a burn starts
    end_of_shots: float  # last shot time
    life: float  # s, one burn
    duration: float  # status duration factor


def burns(times: list[float], p: float, life: float, duration: float) -> Burns:
    """A burn starts at the shot where expected Heat procs reach one; when sparse, also at
    each later shot that reaches the next one."""
    if not p or not times:
        return Burns(False, [], 0.0, life, duration)
    gap = (times[1] - times[0]) / p if len(times) > 1 else life
    landed = [i for i in range(len(times)) if _whole((i + 1) * p) > _whole(i * p)]
    sparse = gap > life
    starts = [times[i] for i in (landed if sparse else landed[:1])]
    return Burns(sparse, starts, times[-1], life, duration)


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

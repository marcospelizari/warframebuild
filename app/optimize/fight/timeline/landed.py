"""Procs the shots of one timeline leave on the target, with Tau's Status Chance
vulnerability: each shot's status chance x `status_vulnerability` of the Tau stacks its
earlier shots left: Tau raises the status chance of "all subsequent attacks" (saved
Tau_Damage:8), 10% per stack (:13, :15, :17).

A shot's procs at status-chance bonus b are its procs at no bonus + b x the gain at +100%
(the vulnerability's cap): exact for status-chance procs and forced procs; procs that need
another proc (Internal Bleeding) are a straight line between the two. Split procs (`Split`)
are added per shot, without the Tau bonus.
"""

import math
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass, replace

from app.domain.damage.damage_type import DamageType
from app.domain.damage.hit import ModdedHit
from app.domain.status.debuffs import Stacking, status_vulnerability
from app.optimize.fight.timeline.procs import Procs, per_shot

TAU = DamageType.TAU
TIME_EPS = 1e-6  # s


def at_cap(hit: ModdedHit) -> ModdedHit:
    """`hit` with the vulnerability's top bonus, +100% status chance (Status_Effect:88)."""
    return replace(hit, status_chance=hit.status_chance * 2)


def mixed(base: Procs, top: Procs, bonus: float) -> Procs:
    """Procs of one part at status-chance bonus `bonus` (0 to 1)."""
    if not bonus:
        return base

    def line(a: dict[DamageType, float], b: dict[DamageType, float]) -> dict[DamageType, float]:
        return {t: a.get(t, 0.0) + bonus * (b.get(t, 0.0) - a.get(t, 0.0)) for t in a | b}

    return Procs(line(base.normal, top.normal), line(base.on_crit, top.on_crit), base.crit_ratio)


@dataclass(frozen=True)
class Split:
    """Split procs the shots add (`status.split`), as running sums over the shots from 0."""

    procs: dict[DamageType, list[float]]
    log_missed: dict[DamageType, list[float]]  # of the chance a shot adds none

    @classmethod
    def of(cls, shots: list[tuple[dict[DamageType, float], dict[DamageType, float]]]) -> "Split":
        """`shots`: each shot's split procs and no-proc chances."""
        types = sorted({dt for procs, _ in shots for dt in procs})
        procs = {dt: [0.0] for dt in types}
        log = {dt: [0.0] for dt in types}
        for p, missed in shots:
            for dt in types:
                procs[dt].append(procs[dt][-1] + p.get(dt, 0.0))
                log[dt].append(log[dt][-1] + math.log(missed.get(dt, 1.0)))
        return cls(procs, log)


@dataclass(frozen=True)
class Landed:
    times: list[float]
    procs: dict[DamageType, float]  # per shot, no Tau bonus
    gain: dict[DamageType, float]  # added per shot at +100% status chance
    missed: dict[DamageType, float]  # chance a shot applies none, no Tau bonus
    missed_gain: dict[DamageType, float]  # factor on `missed` at +100%
    bonus: list[float]  # status-chance bonus of each shot; empty: none
    cum: list[float]  # running sums of `bonus`, from 0
    split: Split | None = None

    @property
    def types(self) -> list[DamageType]:
        """Every type the shots may proc."""
        extra = [dt for dt in self.split.procs if dt not in self.missed] if self.split else []
        return [*self.missed, *extra]

    def _span(self, t: float, window: float) -> tuple[int, int]:
        """Shots inside `window` seconds before `t`, as a slice; a shot's own procs never
        count at its own time."""
        before = t - TIME_EPS
        return bisect_right(self.times, before - window), bisect_left(self.times, before)

    def count(self, t: float, window: float) -> tuple[int, float]:
        """Shots inside `window` seconds before `t` and their summed bonus."""
        lo, hi = self._span(t, window)
        return hi - lo, (self.cum[hi] - self.cum[lo]) if self.bonus else 0.0

    def live(self, dt: DamageType, t: float, window: float) -> float:
        """Expected procs of `dt` on the target at `t` from shots inside `window`."""
        p, g = self.procs.get(dt, 0.0), self.gain.get(dt, 0.0)
        split = self.split.procs.get(dt) if self.split else None
        if not (p or g or split):
            return 0.0
        n, b = self.count(t, window)
        if split is None:
            return p * n + g * b
        lo, hi = self._span(t, window)
        return p * n + g * b + split[hi] - split[lo]

    def missed_at(self, dt: DamageType, t: float, window: float) -> float:
        """Chance no proc of `dt` from shots inside `window` is live at `t`."""
        n, b = self.count(t, window)
        missed = float(self.missed.get(dt, 1.0) ** n * self.missed_gain.get(dt, 1.0) ** b)
        log = self.split.log_missed.get(dt) if self.split else None
        if log is None:
            return missed
        lo, hi = self._span(t, window)
        return missed * math.exp(log[hi] - log[lo])


def landed(
    times: list[float],
    own: list[Procs],
    top: list[Procs] | None,
    missed: tuple[dict[DamageType, float], dict[DamageType, float]],
    tau: tuple[Stacking, float],
    before: Callable[[float], float] | None,
) -> Landed:
    """`top`: each part's procs at +100% status chance, None when nothing applies Tau;
    `missed`: the no-proc chances at no bonus and at +100%; `tau`: the stacking rule and one
    stack's window (s); `before`: Tau stacks the stretches before left at a time."""
    procs = per_shot(own)
    if top is None:
        return Landed(times, procs, {}, missed[0], {}, [], [])
    high = per_shot(top)
    gain = {t: high.get(t, 0.0) - procs.get(t, 0.0) for t in procs | high}
    ratio = {t: (m / missed[0][t] if missed[0][t] else 1.0) for t, m in missed[1].items()}
    rule, window = tau
    bonus: list[float] = []
    cum, tau_cum = [0.0], [0.0]
    p, g = procs.get(TAU, 0.0), gain.get(TAU, 0.0)
    for t in times:
        point = t - TIME_EPS
        lo, hi = bisect_right(times, point - window), bisect_left(times, point)
        stacks = tau_cum[hi] - tau_cum[lo] + (before(t) if before else 0.0)
        b = status_vulnerability(rule, stacks) - 1
        bonus.append(b)
        cum.append(cum[-1] + b)
        tau_cum.append(tau_cum[-1] + p + g * b)
    return Landed(times, procs, gain, missed[0], ratio, bonus, cum)

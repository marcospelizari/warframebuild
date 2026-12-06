"""Effective fire rate and time spent shooting (saved Damage/Calculation: Average Burst DPS,
Average Sustained DPS; saved Fire_Rate).

Per attack: a charge time means the charge formula, a burst count the burst formula,
otherwise the modded fire rate (Auto, Semi, Duplex, Held; Auto-Spool assumed fully spooled;
ACTIVE detonation guns assumed the same). `rate_factor` is the fire-rate multiplier from
mods (`stats.modded(1, FIRE_RATE, ...)`): it scales the fire rate and divides the charge
time (at most 10x the base charge, Fire_Rate) and the burst delay (only when it speeds up:
"Burst Delay is not affected by net negative Fire Rate bonuses").
"""

import math
from dataclasses import dataclass
from typing import NamedTuple

CHARGE_CAP = 10  # charge time never exceeds 10x its base (Fire_Rate:29)
# Semi-auto shots per second a player clicks: the owner's rate on Strun Prime, 4.0-5.5/s
# against caps of 6.5-8 (clips 2026-12-04, cache/builds-to-test.md; PLAN G158).
CLICK_RATE = 5.0


class Spool(NamedTuple):
    """Fire rate falls linearly from 100% to `floor` over `shots` shots of one held burst."""

    floor: float
    shots: int


@dataclass(frozen=True)
class Firing:
    fire_rate: float | None  # base; None = no delay between shots (Lanka)
    charge_time: float | None  # base
    burst_count: int | None
    burst_delay: float | None  # base
    bow: bool  # bows: rate = 1 / (charge + reload), Fire_Rate
    magazine: float | None  # modded; None = no magazine
    ammo_cost: float  # ammo per shot; 0 = the attack uses no ammo
    reload_time: float  # modded
    no_reload: bool  # Epitaph
    reload_replaces_shot: bool  # Vectis
    # Incarnon Form: `magazine` is its own charges, no reload; its shots end when they are
    # spent and the gun reverts to its normal form (saved Incarnon:184, Laetum:42).
    ends_when_empty: bool = False
    clicked: bool = False  # semi-auto: at most CLICK_RATE shots/s
    spool: Spool | None = None


def charge_time(f: Firing, rate_factor: float) -> float | None:
    """Modded charge time: base / fire-rate factor, at most 10x the base, reached from -90%
    on (Fire_Rate:29); so a factor at or below 0 (bows: fire-rate mods count x2) is 10x."""
    if not f.charge_time:
        return None
    if rate_factor <= 0:
        return CHARGE_CAP * f.charge_time
    return min(f.charge_time / rate_factor, CHARGE_CAP * f.charge_time)


def full_charge_volley(charge_time: float, magazine: float) -> tuple[int, float]:
    """(rockets, base charge time) of a full charge that fires the whole magazine: one rocket
    per base charge, as many as the magazine holds, magazine mods included (saved
    Prisma_Angstrum:16, :51-52; Fire_Rate:111 "0.20/0.60 sec single/3 rocket(s), scales with
    magazine size"). Fire-rate mods then divide the whole charge (Fire_Rate:24)."""
    rockets = max(1, math.floor(magazine + 1e-9))
    return rockets, charge_time * rockets


def effective_fire_rate(f: Firing, rate_factor: float) -> float:
    """0 when the fire-rate factor is at or below 0 and nothing caps it (no saved floor)."""
    charge = charge_time(f, rate_factor)
    if charge is not None and f.bow:
        return 1 / (charge + f.reload_time)
    if rate_factor <= 0:
        return 0.0
    rate = f.fire_rate * rate_factor if f.fire_rate is not None else None
    if charge is not None:
        return 1 / (charge + (1 / rate if rate else 0.0))
    if rate is None:
        raise ValueError("no fire rate and no charge time")
    if f.burst_count and f.burst_count > 1:
        delay = (f.burst_delay or 0.0) / max(rate_factor, 1.0)
        return f.burst_count / (1 / rate + (f.burst_count - 1) * delay)
    rate *= spooled(f)
    return min(rate, CLICK_RATE) if f.clicked else rate


def spooled(f: Firing) -> float:
    """Mean fire-rate factor over one held burst (the charges or a magazine): the k-th shot
    at 1 - (1 - floor) x min(k, shots) / shots (saved Phenmor:14); 1 without a spool."""
    if f.spool is None:
        return 1.0
    floor, shots = f.spool
    n = charge_shots(f) if f.ends_when_empty else shots_per_magazine(f)
    if n is None:
        return floor
    gaps = math.fsum(1 / (1 - (1 - floor) * min(k, shots) / shots) for k in range(n))
    return n / gaps


def shots_per_magazine(f: Firing) -> int | None:
    """Whole shots between reloads; None = the gun never reloads. Bows reload every shot."""
    if f.no_reload or f.magazine is None or f.ammo_cost <= 0:
        return None
    if f.bow and f.charge_time:
        return 1
    return max(1, math.floor(f.magazine / f.ammo_cost + 1e-9))


def charge_shots(f: Firing) -> int | None:
    """Shots the Incarnon charges hold: a charge per ammo cost of a shot, multishot free
    (saved Multishot:6); None = no charges or shots cost none."""
    if f.magazine is None or f.ammo_cost <= 0:
        return None
    return max(1, math.floor(f.magazine / f.ammo_cost + 1e-9))


def reload_cycle(f: Firing, effective_rate: float) -> float | None:
    """Seconds from one reload to the next; None = never reloads."""
    shots = shots_per_magazine(f)
    if shots is None or effective_rate <= 0 or f.ends_when_empty:
        return None
    if f.bow and f.charge_time:
        return 1 / effective_rate  # the bow formula already holds the reload
    fired = shots - 1 if f.reload_replaces_shot else shots
    return fired / effective_rate + f.reload_time


def shooting_share(f: Firing, effective_rate: float) -> float:
    """Share of time spent shooting: sustained DPS = burst DPS x this."""
    if f.no_reload or f.magazine is None or f.ammo_cost <= 0 or (f.bow and f.charge_time):
        return 1.0  # no reload, or the bow formula already holds it
    if f.ends_when_empty:
        return 1.0  # no reload while the charges last
    shots = f.magazine / f.ammo_cost
    if shots <= 0:
        return 0.0
    denominator = effective_rate * f.reload_time + shots
    if f.reload_replaces_shot:
        denominator -= 1
    return min(1.0, shots / denominator) if denominator > 0 else 1.0


def shot_times(f: Firing, rate_factor: float, until: float) -> list[float]:
    """When each shot lands (PLAN G72): at the end of its own cycle, the first at one
    interval, or at the charge time for charge weapons and bows; an empty magazine adds the
    reload (Vectis: in place of one interval); spent Incarnon charges end the shots."""
    effective_rate = effective_fire_rate(f, rate_factor)
    if effective_rate <= 0:
        return []
    interval = 1 / effective_rate
    first = charge_time(f, rate_factor) or interval
    per_mag = 0 if f.bow and f.charge_time else shots_per_magazine(f) or 0
    last = charge_shots(f) if f.ends_when_empty else None
    out: list[float] = []
    base, k = first - interval, 0  # one interval before this magazine's first shot
    while True:
        if per_mag and k == per_mag:  # empty: the reload, then the next magazine
            base = out[-1] + f.reload_time - (interval if f.reload_replaces_shot else 0.0)
            k = 0
        t = base + (k + 1) / effective_rate  # no drift: 70 shots at 7/s end at 10.0 exactly
        if t > until or len(out) == last:
            return out
        out.append(t)
        k += 1

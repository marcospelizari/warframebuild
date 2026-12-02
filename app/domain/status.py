"""Status effects (G8): proc types beyond the damage types.

A damage-type proc is named by its `DamageType`. Crowd-control effects deal no damage;
some still count as a status type on the target (Condition Overload-style bonuses,
saved `Condition_Overload_(Mechanic)`: Knockdown, Lifted). Also the proc, DoT and
Blast rules (sources in each section).
"""

import math
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.domain.effects import DamageType, FireRateBoost


class CrowdControl(StrEnum):
    KNOCKDOWN = "knockdown"
    LIFTED = "lifted"
    RAGDOLL = "ragdoll"
    STAGGER = "stagger"
    BIG_STAGGER = "big_stagger"
    BLIND = "blind"
    STUN = "stun"


# A guaranteed proc an attack applies regardless of status chance (saved Status_Effect,
# Forced Procs).
ForcedProc = DamageType | CrowdControl


# ---------- proc chances (saved Status_Effect: Status Chance, Damage Distribution) ----------


def proc_shares(damage: Mapping[DamageType, float]) -> dict[DamageType, float]:
    """Chance of each type when a hit procs: its damage / total damage."""
    total = math.fsum(v for v in damage.values() if v > 0)
    return {t: v / total for t, v in damage.items() if v > 0} if total else {}


def expected_procs(
    status_chance: float, shares: Mapping[DamageType, float], forced: Sequence[ForcedProc] = ()
) -> dict[ForcedProc, float]:
    """Expected procs of each type on one projectile: status chance split by damage share
    (above 100% extra procs are drawn independently), plus forced procs."""
    out: dict[ForcedProc, float] = {t: status_chance * s for t, s in shares.items()}
    for proc in forced:
        out[proc] = out.get(proc, 0.0) + 1.0
    return out


def chance_of_at_least_one(status_chance: float, share: float) -> float:
    """Chance one projectile gets at least one proc of a type with damage share `share`:
    floor(chance) guaranteed draws plus one more with the remaining chance."""
    draws = math.floor(status_chance)
    extra = status_chance - draws
    return 1 - (1 - share) ** draws * (1 - extra * share)


def no_proc_chance(
    expected: float, projectiles: float, *, status_chance: float, share: float
) -> float:
    """Chance none of `projectiles` independent projectiles applies a proc of a type, given
    `expected` procs of it over all of them (fractional multishot as a fractional power).
    `status_chance` x `share` of each projectile's expected procs are its own draws: above
    100% a projectile draws more than once, so they count as `chance_of_at_least_one`."""
    if projectiles <= 0 or expected <= 0:
        return 1.0
    each = expected / projectiles
    if status_chance >= 1:
        each += chance_of_at_least_one(status_chance, share) - status_chance * share
    return float((1 - min(1.0, each)) ** projectiles)


def combined_chance(chances: Sequence[float]) -> float:
    """Independent sources of the same forced proc that apply it at most once per damage
    instance (Hunter Munitions + Internal Bleeding: `1 - (1 - a)(1 - b)`, saved
    Hunter_Munitions / Internal_Bleeding)."""
    miss = 1.0
    for p in chances:
        miss *= 1 - min(1.0, max(0.0, p))
    return 1 - miss


def boosted(value: float, boost: FireRateBoost | None, fire_rate: float) -> float:
    """Internal Bleeding: x2 while the modded fire rate is strictly below 2.5."""
    return value * boost.factor if boost and fire_rate < boost.below else value


# ---------- damage over time (saved Damage/Calculation, Damage Over Time) ----------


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


def heat_ticks(
    procs: Sequence[tuple[float, float, float]],
    tick_factor: float,
    life: float,
    refreshed: bool,
    until: float,
    first_tick_s: float,
) -> list[tuple[float, float]]:
    """Heat's one pooled tick per second (saved Heat_Damage:66; Damage/Calculation, DoT):
    `(sum of live seeds + 1) x C x M`, from `first_tick_s` after the first proc. `procs`: (time,
    expected seeds, expected procs) per hit; `tick_factor` = C x M. Each proc refreshes all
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
            out.append((tick, (seeds + min(1.0, count)) * tick_factor))
        tick += 1.0
    return out


# An unpooled DoT proc: (time, expected seeds x C x M, expected procs, procs x C x M, ticks).
DotProc = tuple[float, float, float, float, int]


def dot_events(
    procs: Sequence[DotProc], first_tick_s: float, eps: float, shared: bool, one_clock: bool
) -> list[tuple[float, float]]:
    """(time, damage) of an unpooled DoT's ticks, `(seeds + 1) x C x M` (Calculation:625), each
    proc's `ticks` once a second from `first_tick_s` after it. Slash and Toxin stacks tick
    apart, each with its +1 (:634). `shared` (Gas, Electricity): same-moment contributions
    (closer than `eps`) are one tick with one +1 (:631, :633), below one expected proc scaled
    by it, at the procs' mean C x M. `one_clock` (Gas): a proc joins the cloud's next tick
    (:631; Gas_Damage:20, :44); the clock restarts at a proc that finds no tick left
    (assumption: the cloud's own timer is not modelled)."""
    groups: dict[int, list[float]] = {}  # moment -> [time, seeds, procs, procs x C x M]
    out: list[tuple[float, float]] = []
    start, end = 0.0, -math.inf  # the cloud's clock start and its last pending tick
    for t, seeds, p, factor, n in sorted(procs, key=lambda x: x[0]):
        first = t + first_tick_s
        if one_clock:
            start = first if first > end + eps else start
            first = start + math.ceil(first - start - eps)
            end = max(end, first + n - 1)
        for at in (first + j for j in range(n)):
            if not shared:
                out.append((at, seeds + factor))
                continue
            g = groups.setdefault(round(at / eps), [at, 0.0, 0.0, 0.0])
            g[1], g[2], g[3] = g[1] + seeds, g[2] + p, g[3] + factor
    for at, seeds, count, factor in (groups[k] for k in sorted(groups)):
        if count > 0:
            out.append((at, seeds + min(1.0, count) * factor / count))
    return out


# ---------- Blast (saved Blast_Damage; Damage/Calculation: stack-and-detonate) ----------


class Detonation(BaseModel):
    """Blast stacks: `cap` active stacks detonate at once; each stack deals `proc` x modded
    base damage to its target; `radial` x each stack's hit damage hits other enemies within
    `radius_m`."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    cap: Annotated[int, Field(ge=1)]
    proc: Annotated[float, Field(gt=0)]
    radial: Annotated[float, Field(ge=0)]
    radius_m: Annotated[float, Field(gt=0)]


def blast_proc(
    blast: Detonation,
    modded_base: float,
    hit_multiplier: float,
    faction: float = 1.0,
    status_damage: float = 0.0,
) -> float:
    """What one stack deals to its target: `proc` (0.3) x modded base damage (no element or physical
    bonuses) x the hit's crit and body part (`hit_multiplier`, faction already in it) x
    faction again x (1 + status damage) (Blast_Damage:30-44; at least 1, Calculation:644)."""
    return max(1.0, blast.proc * modded_base * hit_multiplier * faction * (1 + status_damage))


Fuse = float | Sequence[float]  # one fuse for every stack, or each stack's own


def blast_hits(
    stacks: Sequence[tuple[float, float, float]], fuse: Fuse, cap: int
) -> list[tuple[float, float]]:
    """Blast damage on the target: (time, expected stacks, one stack's damage) per hit ->
    (time, damage). Each stack hits its target when its fuse runs out; at `cap` active stacks
    they all hit at once. The radial burst never hits the detonating target
    (Blast_Damage:23, :59), so the target takes the same total, only sooner."""
    out: list[tuple[float, float]] = []
    active: list[tuple[float, float, float]] = []  # (fuse end, stacks, one stack's damage)
    for (t, n, damage), f in zip(stacks, _fuses(stacks, fuse), strict=True):
        if any(e <= t for e, _, _ in active):
            out += [(e, sn * sd) for e, sn, sd in active if e <= t]
            active = [a for a in active if a[0] > t]
        active.append((t + f, n, damage))
        if math.fsum(s[1] for s in active) >= cap:
            out.append((t, math.fsum(sn * sd for _, sn, sd in active)))
            active.clear()
    out += [(e, sn * sd) for e, sn, sd in active]
    return out


def _fuses(stacks: Sequence[tuple[float, float, float]], fuse: Fuse) -> Sequence[float]:
    return [fuse] * len(stacks) if isinstance(fuse, int | float) else fuse


def blast_detonation(blast: Detonation, stack_hits: Sequence[float]) -> float:
    """The radial burst on *other* enemies in 5 m: `radial` (10) x the stacks' hit damage,
    i.e. 300% base per stack (not scored: the detonating target never takes it,
    Blast_Damage:23)."""
    return blast.radial * math.fsum(stack_hits)


def blast_bursts(
    stacks: Sequence[tuple[float, float, float]], fuse: Fuse, cap: int
) -> list[tuple[float, float]]:
    """(time, summed stack hits) of each detonation at `cap` active stacks, the ones whose
    radial burst reaches other enemies; stacks that run out their fuse deal no radial damage
    (Blast_Damage:23, :46). `stacks` as in `blast_hits`."""
    out: list[tuple[float, float]] = []
    active: list[tuple[float, float, float]] = []
    for (t, n, damage), f in zip(stacks, _fuses(stacks, fuse), strict=True):
        active = [a for a in active if a[0] > t]
        active.append((t + f, n, damage))
        if math.fsum(s[1] for s in active) >= cap:
            out.append((t, math.fsum(sn * sd for _, sn, sd in active)))
            active.clear()
    return out


def blast_live(
    stacks: Sequence[tuple[float, float, float]], fuse: Fuse, cap: int, at: float
) -> float:
    """Summed hits of the stacks live at `at`, the killing hit's own included: they detonate
    radially when the enemy dies (Blast_Damage:23, :65)."""
    active: list[tuple[float, float, float]] = []
    for (t, n, damage), f in zip(stacks, _fuses(stacks, fuse), strict=True):
        if t > at:
            break
        active = [a for a in active if a[0] > t]
        active.append((t + f, n, damage))
        if math.fsum(s[1] for s in active) >= cap:
            active.clear()
    return math.fsum(n * d for e, n, d in active if e > at)

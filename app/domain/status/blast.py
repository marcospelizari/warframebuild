"""Blast (saved Blast_Damage; Damage/Calculation: stack-and-detonate)."""

import math
from collections.abc import Sequence
from typing import Annotated, NamedTuple

from pydantic import BaseModel, ConfigDict, Field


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


class BlastStack(NamedTuple):
    """One hit's Blast stacks on the target."""

    time: float
    stacks: float  # expected stacks
    damage: float  # one stack's hit on the target (`blast_proc`)


Fuse = float | Sequence[float]  # one fuse for every stack, or each stack's own


def blast_hits(stacks: Sequence[BlastStack], fuse: Fuse, cap: int) -> list[tuple[float, float]]:
    """Blast damage on the target, (time, damage), from each hit's stacks. Each stack hits its
    target when its fuse runs out; at `cap` active stacks they all hit at once. The radial
    burst never hits the detonating target (Blast_Damage:23, :59), so the target takes the
    same total, only sooner."""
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


def _fuses(stacks: Sequence[BlastStack], fuse: Fuse) -> Sequence[float]:
    return [fuse] * len(stacks) if isinstance(fuse, int | float) else fuse


def blast_detonation(blast: Detonation, stack_hits: Sequence[float]) -> float:
    """The radial burst on *other* enemies in 5 m: `radial` (10) x the stacks' hit damage,
    i.e. 300% base per stack (not scored: the detonating target never takes it,
    Blast_Damage:23)."""
    return blast.radial * math.fsum(stack_hits)


def blast_bursts(stacks: Sequence[BlastStack], fuse: Fuse, cap: int) -> list[tuple[float, float]]:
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


def blast_live(stacks: Sequence[BlastStack], fuse: Fuse, cap: int, at: float) -> float:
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


def blast_detonations(
    stacks: Sequence[BlastStack], fuse: Fuse, cap: int, death: float | None
) -> list[tuple[float, float]]:
    """(time, summed stack hits) of an enemy's radial detonations: at `cap` stacks while it
    lives, and the stacks live when it dies at `death` (None: alive) (Blast_Damage:23, :46,
    :65)."""
    out = [(t, v) for t, v in blast_bursts(stacks, fuse, cap) if death is None or t <= death]
    live = blast_live(stacks, fuse, cap, death) if death is not None else 0.0
    return [*out, (death, live)] if death is not None and live > 0 else out

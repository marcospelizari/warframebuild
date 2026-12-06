"""The DoT procs and Blast stack one hit seeds on the target (`Timeline._fill`)."""

from typing import NamedTuple

from app.domain.damage.damage_type import DamageType
from app.domain.damage.hit import ModdedHit
from app.domain.enemies.faction import Faction
from app.domain.status.blast import BlastStack, blast_proc
from app.domain.status.dot import Dot, DotProc, dot_seed, dot_tick, dot_ticks
from app.domain.status.rules import POOLED, StatusRules
from app.optimize.fight.timeline.heat_burn import HeatHit
from app.optimize.fight.timeline.procs import Procs


class Seeded(NamedTuple):
    heat: list[HeatHit]  # pooled types (Heat): one burn per target
    ticking: list[tuple[DamageType, DotProc]]  # every other DoT
    blast: list[BlastStack]


def seeded(
    t: float,
    hit: ModdedHit,
    own: Procs,
    factor: float,
    bane: Faction | None,
    rules: StatusRules,
    dots: dict[DamageType, Dot],
    window: dict[DamageType, float],
) -> Seeded:
    """`hit` at `t` with its damage `factor` (Bane included): its procs' DoT seeds and its
    Blast stack."""
    out = Seeded([], [], [])
    seed = dot_seed(hit.modded_base, factor)
    bane_x = hit.faction_multiplier.get(bane, 1.0) if bane else 1.0
    for dt, p, ratio in own.seeded():
        if (dot := dots.get(dt)) is None:
            continue
        s = seed * ratio
        bonus = hit.element_bonus.get(dt, 0.0)
        status = hit.status_damage + hit.type_status_damage.get(dt, 0.0)
        tick = dot_tick(dot, s, dt, bonus, bane_x, status)
        if dt in POOLED:
            out.heat.append(HeatHit(t, p * s, p, tick / (s + 1)))
            continue
        n, f = dot_ticks(dot, window[dt], hit.status_duration), tick / (s + 1)
        out.ticking.append((dt, DotProc(t, p * s * f, p, p * f, n)))
    if blast := own.total.get(DamageType.BLAST):
        stack = blast_proc(rules.blast, hit.modded_base, factor, bane_x, hit.status_damage)
        out.blast.append(BlastStack(t, blast, stack))
    return out

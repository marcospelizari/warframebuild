"""DoT ticks and Blast hits pooled over every stretch of one fight (`Timeline.events`)."""

from typing import TYPE_CHECKING, NamedTuple

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import CAP_S
from app.domain.status.blast import BlastStack, blast_hits
from app.domain.status.dot import Dot, dot_events
from app.domain.status.rules import ONE_CLOCK, SHARED_TICK
from app.optimize.fight.timeline.heat_burn import HeatHits, pooled_ticks
from app.optimize.fight.timeline.landed import TIME_EPS

if TYPE_CHECKING:
    from app.optimize.fight.timeline import Timeline

HEAT, BLAST = DamageType.HEAT, DamageType.BLAST


class Pool(NamedTuple):
    adds: list[tuple[float, DamageType, float, bool]]  # (time, type, damage, bleed-like)
    blast: tuple[list[BlastStack], list[float], int]  # every stretch's stacks, fuses, cap


def pooled(dots: dict[DamageType, Dot], parts: "list[Timeline]") -> Pool:
    """One Heat burn, one Gas/Electricity tick per moment, and every stretch's Blast stacks
    to the cap (Blast_Damage:23), over `parts`, the fight's stretches."""
    adds: list[tuple[float, DamageType, float, bool]] = []
    hits = [HeatHits(p.heat, p.times, p.window[HEAT] * p.duration) for p in parts]
    if any(h.heat for h in hits):
        adds += [(t, HEAT, v, False) for t, v in pooled_ticks(hits, dots[HEAT].first_tick_s, CAP_S)]
    for dt in sorted({dt for p in parts for dt in p.ticking}):
        procs = [x for p in parts for x in p.ticking.get(dt, ())]
        kinds = dt in SHARED_TICK, dt in ONE_CLOCK  # one tick per moment; Gas's one clock
        adds += [
            (t, dt, v, True) for t, v in dot_events(procs, dots[dt].first_tick_s, TIME_EPS, *kinds)
        ]
    stacks = [s for p in parts for s in p.blast_stacks]
    fuses = [p.window[BLAST] * p.duration for p in parts for _ in p.blast_stacks]
    cap = max(p.rules.blast.cap for p in parts)
    adds += [(t, BLAST, v, False) for t, v in blast_hits(stacks, fuses, cap)]
    return Pool(adds, (stacks, fuses, cap))

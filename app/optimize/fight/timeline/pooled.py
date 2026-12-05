"""DoT ticks and Blast hits pooled over every stretch of one fight (`Timeline.events`)."""

from typing import TYPE_CHECKING

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import CAP_S
from app.domain.status.blast import blast_hits
from app.domain.status.dot import dot_events
from app.domain.status.rules import ONE_CLOCK, SHARED_TICK
from app.optimize.fight.timeline.heat_burn import HeatHits, pooled_ticks
from app.optimize.fight.timeline.landed import TIME_EPS

if TYPE_CHECKING:
    from app.optimize.fight.timeline import Timeline

HEAT, BLAST = DamageType.HEAT, DamageType.BLAST


def pooled(tl: "Timeline", parts: "list[Timeline]") -> None:
    """Adds to `tl` one Heat burn, one Gas/Electricity tick per moment, and every stretch's
    Blast stacks to the cap (Blast_Damage:23)."""
    hits = [HeatHits(p.heat, p.times, p.window[HEAT] * p.duration) for p in parts]
    if any(h.heat for h in hits):
        for tick, v in pooled_ticks(hits, tl.dots[HEAT].first_tick_s, CAP_S):
            tl._add(tick, HEAT, v)
    for dt in sorted({dt for p in parts for dt in p.ticking}):
        procs = [x for p in parts for x in p.ticking.get(dt, ())]
        kinds = dt in SHARED_TICK, dt in ONE_CLOCK  # one tick per moment; Gas's one clock
        for at, v in dot_events(procs, tl.dots[dt].first_tick_s, TIME_EPS, *kinds):
            tl._add(at, dt, v, slash=True)
    fuses = [p.window[BLAST] * p.duration for p in parts for _ in p.blast_stacks]
    tl.blast_stacks, tl.blast_fuses = [s for p in parts for s in p.blast_stacks], fuses
    tl.blast_cap = max(p.rules.blast.cap for p in parts)
    for at, v in blast_hits(tl.blast_stacks, tl.blast_fuses, tl.blast_cap):
        tl._add(at, BLAST, v)

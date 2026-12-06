"""The DoT ticks of a target's timeline that reach the enemies around it (crowd score)."""

from bisect import bisect_right
from dataclasses import dataclass, field, replace

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import INDEX, Event
from app.domain.enemies.crowd import kept_share
from app.domain.status.dot import dot_ticks
from app.optimize.fight.timeline import Timeline
from app.optimize.fight.timeline.landed import TIME_EPS
from app.optimize.fight.timeline.table import Table


@dataclass
class AreaTicks(Timeline):
    """The target's timeline keeping only its `area_ticks` DoT ticks, what reaches around it.
    Its `blast_stacks` are the target's. With Blast procs it also keeps every damage
    (`whole`), the target's own fight for the bursts of the enemies around it."""

    reach: dict[DamageType, float] = field(init=False)  # DoT type -> radius, m
    whole: Table | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.reach = self.rules.area_ticks

    def events(self) -> list[Event]:
        chain = [p for p in self.chain() if isinstance(p, AreaTicks)]  # stretches: type(self)
        keep = any(p.procs.get(DamageType.BLAST) for p in chain if p.times)
        for p in chain:
            p.whole = Table() if keep else None
        out = super().events()
        whole = self.whole
        if whole is not None:
            for p in chain:
                if p is not self and p.whole is not None:
                    whole.merge(p.whole)
        return out

    def own_events(self) -> list[Event] | None:
        """`Timeline.events` of the same target, after `events`; None: not kept."""
        return None if self.whole is None else self.whole.events(self.debuffs_at)

    def _add(
        self, t: float, dt: DamageType, v: float, *, slash: bool = False, cinematic: bool = False
    ) -> None:
        if self.whole is not None:
            ticks, self.table = self.table, self.whole
            super()._add(t, dt, v, slash=slash, cinematic=cinematic)
            self.table = ticks
        if slash and dt in self.reach:
            super()._add(t, dt, v, slash=slash, cinematic=cinematic)


def capped(events: list[Event], tl: AreaTicks) -> list[Event]:
    """Area ticks with at most `instances_max` live instances of a type on the target, every
    stretch of the fight together."""
    parts = [p for p in tl.chain() if p.times]
    for dt, cap in tl.rules.instances_max.items():
        dot = tl.dots.get(dt)
        if dot is None or not any(p.procs.get(dt) for p in parts):
            continue
        each = [
            (p.procs[dt], dot_ticks(dot, p.window[dt], p.shot.hits[0].status_duration), p.times)
            for p in parts
            if p.procs.get(dt)
        ]
        out = []
        for e in events:
            live = sum(
                n * (bisect_right(ts, e.time + TIME_EPS) - bisect_right(ts, e.time - k + TIME_EPS))
                for n, k, ts in each
            )
            armored = list(e.armored)
            armored[INDEX[dt]] *= kept_share(live, cap)
            out.append(replace(e, armored=armored))
        events = out
    return events

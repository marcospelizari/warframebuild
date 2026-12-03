"""The DoT ticks of a target's timeline that reach the enemies around it (crowd score)."""

from bisect import bisect_right
from dataclasses import dataclass, field, replace

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import INDEX, Event
from app.domain.enemies.crowd import kept_share
from app.domain.status.dot import dot_ticks
from app.optimize.fight.timeline import Timeline
from app.optimize.fight.timeline.landed import TIME_EPS


@dataclass
class AreaTicks(Timeline):
    """The target's timeline keeping only its `area_ticks` DoT ticks, what reaches around it.
    Its `blast_stacks` are the target's."""

    reach: dict[DamageType, float] = field(init=False)  # DoT type -> radius, m

    def __post_init__(self) -> None:
        super().__post_init__()
        self.reach = self.rules.area_ticks

    def _add(
        self, t: float, dt: DamageType, v: float, *, slash: bool = False, cinematic: bool = False
    ) -> None:
        if slash and dt in self.reach:
            super()._add(t, dt, v, slash=slash, cinematic=cinematic)


def capped(events: list[Event], tl: AreaTicks) -> list[Event]:
    """Area ticks with at most `instances_max` live instances of a type on the target, the
    form's and the reverted normal form's together."""
    parts = [tl, *([tl.after] if tl.after is not None and tl.after.times else [])]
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

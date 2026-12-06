"""Split procs over a stretch's shots (`status.split`): each combined element's extra base
procs from the first shot whose target holds `SPLIT_AT` of its stacks."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.domain.damage.damage_type import DamageType
from app.domain.damage.hit import ModdedHit
from app.domain.mods.effects import Effect
from app.domain.status.split import SPLIT_AT
from app.optimize.fight.shot import Part
from app.optimize.fight.timeline.landed import Split
from app.optimize.fight.timeline.procs import Procs, per_shot, split_missed, split_procs

HEAT = DamageType.HEAT
On = frozenset[DamageType]


@dataclass(frozen=True)
class SplitPlan:
    on: list[On]  # per shot: the elements whose split procs are on
    owns: dict[On, list[Procs]]  # each shot part's split procs per set of elements on
    split: Split  # per shot: split procs and their miss chances, for `Landed`

    def heat(self, base: float) -> list[float] | None:
        """Each shot's Heat procs with `base` (own Heat per shot); None: no split Heat."""
        extra = [_procs_of(self.owns[on], HEAT) for on in self.on]
        return [base + x for x in extra] if any(extra) else None


def _procs_of(owns: list[Procs], dt: DamageType) -> float:
    return per_shot(owns).get(dt, 0.0)


def split_plan(
    hits: Sequence[ModdedHit],
    parts: Sequence[Part],
    forced: Sequence[Effect],
    times: Sequence[float],
    stacks: Callable[[DamageType, float], float],
) -> SplitPlan | None:
    """None when no shot part splits any element."""
    split = [split_procs(h, a, forced) for h, (_, a) in zip(hits, parts, strict=True)]
    elements = sorted({e for s in split for e in s})
    if not elements:
        return None
    none = Procs({}, {}, 1.0)
    on = [frozenset(e for e in elements if stacks(e, t) >= SPLIT_AT) for t in times]
    owns: dict[On, list[Procs]] = {}
    shots = []
    for o in on:
        if o not in owns:
            owns[o] = [Procs(per_shot([s.get(e, none) for e in sorted(o)]), {}, 1.0) for s in split]
        shots.append((per_shot(owns[o]), split_missed(hits, owns[o])))
    return SplitPlan(on, owns, Split.of(shots))

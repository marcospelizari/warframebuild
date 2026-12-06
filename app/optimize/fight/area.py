"""A form's AoE parts that reach the enemies around a target (crowd score)."""

from dataclasses import dataclass

from app.domain.enemies.crowd import Footprint
from app.domain.weapons.kinds import ShotType
from app.optimize.fight.conditions import Resolved, resolve
from app.optimize.fight.loadout import Loadout
from app.optimize.fight.shot import Part


def aoe_parts(lo: Loadout) -> Loadout | None:
    """`lo` with only its AoE parts that have a radius (WFCD falloff end); None: none."""
    parts: list[Part] = [
        Part(s, a)
        for s, a in lo.parts
        if a is not None and a.shot_type == ShotType.AOE and a.footprint() is not None
    ]
    return lo.with_parts(parts) if parts else None


@dataclass(frozen=True)
class Area:
    """A form's AoE parts that have a radius, resolved, and each part's footprint after
    radius mods."""

    lo: Loadout
    res: Resolved
    footprints: list[Footprint]

    @property
    def reach(self) -> float:
        return max(f.end for f in self.footprints)

    @property
    def cloud_m(self) -> float | None:
        """The widest lingering cloud's radius; None without one."""
        return max((f.end for f in self.footprints if f.cloud), default=None)


def area_of(lo: Loadout | None) -> Area | None:
    if lo is None:
        return None
    res = resolve(lo, False)
    out = []
    for hit, (_, a) in zip(res.shot.hits, lo.parts, strict=True):
        f = a.footprint(hit.blast_radius) if a is not None else None
        assert f is not None
        out.append(f)
    return Area(lo, res, out)

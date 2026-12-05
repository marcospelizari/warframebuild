"""A form's AoE parts that reach the enemies around a target (crowd score)."""

from dataclasses import dataclass

from app.domain.weapons.kinds import ShotType
from app.gamedata.models import Attack
from app.optimize.fight.conditions import Resolved, resolve
from app.optimize.fight.loadout import Loadout
from app.optimize.fight.shot import Part


def aoe_parts(lo: Loadout) -> Loadout | None:
    """`lo` with only its AoE parts that have a radius (WFCD falloff end); None: none."""
    parts: list[Part] = [
        Part(s, a) for s, a in lo.parts if a is not None and a.shot_type == ShotType.AOE and _end(a)
    ]
    return lo.with_parts(parts) if parts else None


def _end(a: Attack) -> float | None:
    return a.falloff.end if a.falloff is not None else None


@dataclass(frozen=True)
class Area:
    """A form's AoE parts that have a radius, resolved, and their radii after radius mods:
    (falloff start, end, reduction) each; `cloud_m`: the widest lingering cloud's radius
    (`Attack.ticks` > 1), None without one."""

    lo: Loadout
    res: Resolved
    radii: list[tuple[float, float, float]]
    cloud_m: float | None = None


def area_of(lo: Loadout | None) -> Area | None:
    if lo is None:
        return None
    res = resolve(lo, False)
    out = []
    clouds = []
    for hit, (_, a) in zip(res.shot.hits, lo.parts, strict=True):
        assert a is not None and a.falloff is not None and a.falloff.end
        grow = 1 + hit.blast_radius
        start = (a.falloff.start or 0.0) * grow
        out.append((start, a.falloff.end * grow, a.falloff.reduction or 0.0))
        if a.ticks > 1:
            clouds.append(a.falloff.end * grow)
    return Area(lo, res, out, max(clouds, default=None))

"""Area damage on the enemies around a target: radial falloff and the kill rate over a crowd.
The area radii and instance caps are status rules (`StatusRules.area_ticks`,
`instances_max`, `Detonation.radius_m`)."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

# Assumptions (shown with the build): a Steel Path crowd, enemies per m² of blast area,
# and the most one blast reaches (model choices, 2026-11-13). Density fitted to in-game
# kill times of 20 Heavy Gunners (TESTS.md, Strun Prime 2026-12-03/04; PLAN G157).
DENSITY = 1 / 32
# Within a lingering cloud's radius (`Attack.ticks` > 1): the clump stands in it. Fitted to
# Coda Pox clips 175415 and 074820 (2026-12-05, PLAN G164); every other area keeps DENSITY.
CLOUD_DENSITY = 1 / 12
MAX_PRIMED = 12.0


def crowd_density(radius: float, cloud: float | None) -> float:
    """Enemies per m² out to `radius` m: `CLOUD_DENSITY` within a lingering cloud's `cloud` m."""
    return CLOUD_DENSITY if cloud is not None and radius <= cloud else DENSITY


def disc_area(radius: float) -> float:
    """A blast, cloud, slam or glaive explosion covers the full circle of its radius
    (Melee:61)."""
    return math.pi * radius**2


def enemies_in(area: float, density: float | None = None) -> float:
    """Expected enemies in `area` m² at `density` per m² (default `DENSITY`), the target
    included: between 1 and `MAX_PRIMED` (not rounded)."""
    return min(MAX_PRIMED, max(1.0, (DENSITY if density is None else density) * area))


def enemies_within(radius: float, density: float | None = None) -> float:
    """`enemies_in` the disc of `radius` m around the target."""
    return enemies_in(disc_area(radius), density)


@dataclass(frozen=True)
class Footprint:
    """Where one radial attack reaches, after radius mods: full damage out to `start` m,
    linear down to 1 - `reduction` at `end` m, none past it (`ring_falloff`); `cloud`: a
    lingering cloud, whose crowd stands at `CLOUD_DENSITY` (G164)."""

    start: float
    end: float
    reduction: float
    cloud: bool = False

    def share(self, inner: float, outer: float) -> float:
        """Average damage share over the ring `inner`..`outer` m."""
        return ring_falloff(self.start, self.end, self.reduction, inner, outer)


def kept_share(live: float, cap: float) -> float:
    """Share of `live` expected instances that tick when at most `cap` are kept."""
    return 1.0 if live <= cap else cap / live


def ring_falloff(start: float, end: float, reduction: float, inner: float, outer: float) -> float:
    """Average damage share of a radial attack over the ring `inner`..`outer` m, enemies
    spread evenly over its area: full up to `start`, linear down to 1 - `reduction` at `end`
    (Area_of_Effect:18, Damage_Falloff:5, :34), none past `end` (outside the blast)."""
    if outer <= inner:
        return 0.0
    area = _integral(start, end, reduction, outer) - _integral(start, end, reduction, inner)
    return 2 * area / (outer**2 - inner**2)


def _integral(start: float, end: float, reduction: float, r: float) -> float:
    """Integral of share(x) x dx from 0 to `r`."""
    x = min(r, start, end)
    total = x**2 / 2
    if r > start and end > start:
        y = min(r, end)
        k = reduction / (end - start)
        total += (1 + k * start) * (y**2 - start**2) / 2 - k * (y**3 - start**3) / 3
    return total


def crowd_cost(own: float, around: Sequence[tuple[float, float]]) -> float:
    """Cost per kill over a crowd: the target's own cost, plus (enemies, cost) of each group
    around it taking only area damage, as kill rates that add up. A group dies at most once
    per target fight, no fresh group before the next target (PLAN G128):
    1 / (1/own + sum n/max(cost, own))."""
    rate = 1 / own + math.fsum(n / max(c, own) for n, c in around if n > 0)
    return 1 / rate


def ring_neighbours(
    near: float, sizes: Sequence[float], around: float, inside: Sequence[bool]
) -> list[list[float]]:
    """[i][j]: expected enemies of ring j within a radial burst's reach of one enemy of ring
    i. Each enemy has `near` neighbours in reach: the target first when ring i is `inside`
    the reach, the rest spread over the rings by their share of the `around` enemies (an
    even crowd, PLAN G163)."""
    return [[max(0.0, near - inn) * n / around for n in sizes] for inn in inside]

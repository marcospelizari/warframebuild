"""Melee rules (PLAN G96): combo multiplier, a heavy attack's combo, enemies hit,
follow-through and disc falloff. The numbers come from the caller (gamedata `melee_rules.json`)."""

import math


def combo_multiplier(points: float, hits_per_tier: int, max_multiplier: float) -> float:
    """Multiplier at a combo count: 2x at one tier of hits, +1x per tier, capped; 1x below the
    first tier (Melee_Combo:59-92)."""
    tiers = math.floor(points / hits_per_tier + 1e-9)
    return min(max_multiplier, 1.0 + tiers) if tiers >= 1 else 1.0


def slam_combo(initial: float, efficiency: float, regen_per_s: float, cycle_s: float) -> float:
    """Combo points at each slam in steady state. A heavy attack spends the combo and keeps the
    `efficiency` share (Melee_Combo:192); Initial Combo regenerates at `regen_per_s` up to
    `initial` (Melee_Combo:135). So c = min(initial, efficiency x c + regen x cycle), whose
    fixed point is min(initial, regen x cycle / (1 - efficiency))."""
    if not 0 <= efficiency < 1:
        raise ValueError(f"heavy attack efficiency {efficiency} outside [0, 1)")
    return min(initial, regen_per_s * cycle_s / (1 - efficiency))


def enemies_hit(density: float, area: float, cap: float) -> float:
    """Expected enemies in `area` m² at `density` per m², between 1 and `cap` (not rounded)."""
    return min(cap, max(1.0, density * area))


def swing_area(reach: float) -> float:
    """A normal swing covers a frontal half circle of the reach (G96 Q9): pi r² / 2."""
    return math.pi * reach**2 / 2


def disc_area(radius: float) -> float:
    """A slam or a glaive explosion covers the full circle of its radius (Melee:61)."""
    return math.pi * radius**2


def follow_through_total(follow_through: float, enemies: float) -> float:
    """Damage dealt over `enemies` hit in one strike, as a multiple of the first enemy's: the
    n-th enemy takes FT^(n-1), so the total is (1 - FT^n) / (1 - FT), n at FT = 1
    (Melee:825-835). `enemies` may be an expected, non-integer count."""
    if follow_through >= 1:
        return enemies
    return (1 - math.pow(follow_through, enemies)) / (1 - follow_through)


def disc_falloff_average(edge: float) -> float:
    """Average damage share over a disc whose damage falls linearly from 1 at the centre to
    `edge` at the radius (Melee:65, :688), enemies spread evenly over the area:
    (1/(pi R²)) x integral 0..R of (1 - (1 - edge) r/R) 2 pi r dr = 1 - 2(1 - edge)/3
    = (1 + 2 edge) / 3; 0.8 for the heavy slam's 70% edge."""
    return (1 + 2 * edge) / 3

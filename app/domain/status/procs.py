"""Status procs (G8): proc types beyond the damage types, and proc chances.

A damage-type proc is named by its `DamageType`. Crowd-control effects deal no damage;
some still count as a status type on the target (Condition Overload-style bonuses,
saved `Condition_Overload_(Mechanic)`: Knockdown, Lifted).
"""

import math
from collections.abc import Mapping, Sequence
from enum import StrEnum

from app.domain.damage.damage_type import DamageType
from app.domain.mods.effects import FireRateBoost


class CrowdControl(StrEnum):
    KNOCKDOWN = "knockdown"
    LIFTED = "lifted"
    RAGDOLL = "ragdoll"
    STAGGER = "stagger"
    BIG_STAGGER = "big_stagger"
    BLIND = "blind"
    STUN = "stun"


# A guaranteed proc an attack applies regardless of status chance (saved Status_Effect,
# Forced Procs).
ForcedProc = DamageType | CrowdControl


# ---------- proc chances (saved Status_Effect: Status Chance, Damage Distribution) ----------


def proc_shares(damage: Mapping[DamageType, float]) -> dict[DamageType, float]:
    """Chance of each type when a hit procs: its damage / total damage."""
    total = math.fsum(v for v in damage.values() if v > 0)
    return {t: v / total for t, v in damage.items() if v > 0} if total else {}


def expected_procs(
    status_chance: float, shares: Mapping[DamageType, float], forced: Sequence[ForcedProc] = ()
) -> dict[ForcedProc, float]:
    """Expected procs of each type on one projectile: status chance split by damage share
    (above 100% extra procs are drawn independently), plus forced procs."""
    out: dict[ForcedProc, float] = {t: status_chance * s for t, s in shares.items()}
    for proc in forced:
        out[proc] = out.get(proc, 0.0) + 1.0
    return out


def chance_of_at_least_one(status_chance: float, share: float) -> float:
    """Chance one projectile gets at least one proc of a type with damage share `share`:
    floor(chance) guaranteed draws plus one more with the remaining chance."""
    draws = math.floor(status_chance)
    extra = status_chance - draws
    return 1 - (1 - share) ** draws * (1 - extra * share)


def no_proc_chance(
    expected: float, projectiles: float, *, status_chance: float, share: float
) -> float:
    """Chance none of `projectiles` independent projectiles applies a proc of a type, given
    `expected` procs of it over all of them (fractional multishot as a fractional power).
    `status_chance` x `share` of each projectile's expected procs are its own draws: above
    100% a projectile draws more than once, so they count as `chance_of_at_least_one`."""
    if projectiles <= 0 or expected <= 0:
        return 1.0
    each = expected / projectiles
    if status_chance >= 1:
        each += chance_of_at_least_one(status_chance, share) - status_chance * share
    return float((1 - min(1.0, each)) ** projectiles)


def combined_chance(chances: Sequence[float]) -> float:
    """Independent sources of the same forced proc that apply it at most once per damage
    instance (Hunter Munitions + Internal Bleeding: `1 - (1 - a)(1 - b)`, saved
    Hunter_Munitions / Internal_Bleeding)."""
    miss = 1.0
    for p in chances:
        miss *= 1 - min(1.0, max(0.0, p))
    return 1 - miss


def boosted(value: float, boost: FireRateBoost | None, fire_rate: float) -> float:
    """Internal Bleeding: x2 while the modded fire rate is strictly below 2.5."""
    return value * boost.factor if boost and fire_rate < boost.below else value

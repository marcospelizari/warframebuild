"""Weapon kinds the calculator branches on (PLAN G145): the adapters map each source's
spelling to these once, and fail the refresh on a value they do not know."""

from enum import StrEnum


class ModCategory(StrEnum):
    """The weapon slot a mod, arcane or Archon Shard is for: a gun class, or melee (G96)."""

    PRIMARY = "primary"
    SECONDARY = "secondary"
    MELEE = "melee"


class WeaponType(StrEnum):
    PISTOL = "Pistol"
    DUAL_PISTOLS = "Dual Pistols"
    THROWING = "Throwing"
    RIFLE = "Rifle"
    SHOTGUN = "Shotgun"
    SNIPER = "Sniper"
    BOW = "Bow"
    LAUNCHER = "Launcher"
    MELEE = "Melee"  # every melee weapon: arcane slot limits and `Effect.class_values`


class ShotType(StrEnum):
    HIT_SCAN = "Hit-Scan"
    PROJECTILE = "Projectile"
    AOE = "AoE"  # an area part: never headshots, primes the crowd
    DOT = "DoT"  # a damage-over-time pseudo-attack (Tysis "Corrosive DoT")
    THROWN = "Thrown"


class FireTrigger(StrEnum):
    AUTO = "AUTO"
    SEMI = "SEMI"
    BURST = "BURST"
    AUTO_BURST = "Auto Burst"
    CHARGE = "CHARGE"
    HELD = "HELD"  # continuous (beam) weapons
    ACTIVE = "ACTIVE"
    DUPLEX = "DUPLEX"


class FillKind(StrEnum):
    """Hits that fill a gun's Incarnon Transmutation gauge (saved Strun_Incarnon_Genesis:14,
    Stug_Incarnon_Genesis:14)."""

    WEAKPOINT = "weakpoint"
    DIRECT = "direct"

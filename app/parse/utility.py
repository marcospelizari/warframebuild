"""Utility text: lines known to change no damage, which the parser may drop."""

import re

# Utility: lines known to change no damage, sustained DPS or enemy defences. Only these
# are dropped; any other line the parser cannot model stays in `unparsed` (R6), so an
# unknown combat rule can never pass as fully supported.
_UTILITY_STATS = (
    r"Punch Through|Projectile Speed|(?:Weapon )?Recoil|Accuracy|Zoom"
    r"|Beam Range|Movement Speed|Sprint Speed|Dodge Speed|Mobility|Ammo Maximum|Life Steal"
    r"|Heal Rate|Revive Speed|Combo Duration|Shield Recharge Delay|from Health Orbs"
    r"|Magazine Reloaded/s when Holstered|Aim Glide/Wall Latch Duration|Arcane Revive"
    r"|Energy Regen/s|Energy"
    # Melee (G96): heavy slams have no wind-up (Melee:709); combo is held fixed
    r"|Heavy Attack Wind ?Up Speed|Parry Angle|Gore Chance|(?:Additional )?Combo Count Chance"
    r"|Bullet Jump|Parkour Velocity"
)
_UTILITY = re.compile(
    r"(?:and )?[+-]?\d{1,4}(?:\.\d{1,3})?(?:%|m|s)? (?:to )?(?:" + _UTILITY_STATS + r")"
    r"(?: (?:when|while) (?:Aiming|Aim Gliding|Airborne|Sliding|Crouching|Blocking))?"
    r"(?: and [+-]?\d{1,4}%? (?:" + _UTILITY_STATS + r"))?(?: for \d{1,3}s)?\.?"
    r"(?: Stacks up to \d{1,3}x\.?)?"
    r"|Increase (?:Accuracy|(?:Weapon )?Recoil) by [+-]?\d{1,3}%\.?"
    r"|Combo Timer paus(?:es|ed) when weapon is holstered\.?"
    r"|Improves the Blast Radius of weapons with Radial Attacks\.?"
    r"|Reveals target on Minimap for \+?\d{1,3}s\.?"
    r"|Reduces the chance an enemy will hear gunfire by \d{1,3}%\.?"
    r"|Converts (?:Primary|Secondary) ammo pickups to \d{1,3}% of Ammo Pick Up\.?"
    # Incarnon perks (G115): ammo pool, holstered reload, form charge, movement
    r"|Increase (?:Base )?Ammo (?:Capacity to \d{1,4}|Maximum by \+\d{1,4})\.?"
    r"|\+?\d{1,3}% Magazine Reloaded per second (?:when|while) Holstered\.?"
    r"|Headshots Build \+\d{1,3}% more Incarnon Transmutation charge\.?"
    r"|Reach \d{1,2}x Combo and Heavy Attack to activate Incarnon Form\.?"
    r"|Increase Accuracy and Reduce Recoil by \+?\d{1,3}%\.?"
    r"|Reduce the chance an enemy will hear gunfire by \d{1,3}%\.?"
    r"|\+\d{1,3}% Jump and Double Jump Height\.?|Increase Double Jump strength by \+\d{1,3}%\.?"
    r"|Gain \+\d mid-air jumps\.?|Gain \+\d{1,3}% Movement Speed per Melee Combo Multiplier\.?",
    re.IGNORECASE,
)


def unmodelled(line: str) -> bool:
    return not _UTILITY.fullmatch(line)

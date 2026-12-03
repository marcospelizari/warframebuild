"""Condition Overload-style "Direct Damage" bonus (Galvanized Aptitude/Savvy/Shot), saved
Condition_Overload_(Mechanic): Mechanics, Application Behaviors, Math.

The bonus is `value x stacks x status types on the target` and joins the damage in one of
three ways per attack: `adding` (with the Serration group: `(damage bonuses x other
multipliers) + bonus`), `multiplying` (a separate factor) or `none` (AoE parts, some
attacks). The page's catalog lists only discrepant attacks and says anything not listed is
adding, so `adding` is the default even for projectiles (which the page says "tend to"
multiply). Which one an attack uses is data (weapons.json,
reference/galvanized_behaviour.json).
"""

from dataclasses import replace
from enum import StrEnum

from app.domain.damage.composition import scaled
from app.domain.damage.hit import ModdedHit


class DirectBonus(StrEnum):
    ADDING = "adding"
    MULTIPLYING = "multiplying"
    NONE = "none"


def bonus(value: float, stacks: int, status_types: int) -> float:
    """+40% per status type at 2 stacks with 2 types on the target -> 1.6."""
    if stacks < 0 or status_types < 0:
        raise ValueError("stacks and status types are counts")
    return value * stacks * status_types


def damage_factor(behaviour: DirectBonus, damage_multiplier: float, direct: float) -> float:
    """Factor on the base damage once the direct bonus applies; `damage_multiplier` is the
    hit's own (Serration group x separate damage factors)."""
    if behaviour == DirectBonus.ADDING:
        return damage_multiplier + direct
    if behaviour == DirectBonus.MULTIPLYING:
        return damage_multiplier * (1 + direct)
    return damage_multiplier


def with_direct_bonus(hit: ModdedHit, behaviour: DirectBonus, direct: float) -> ModdedHit:
    """The hit with a Galvanized-style bonus applied the attack's way.

    `direct` is the summed bonus of every CO-like source: they stack additively with each
    other (saved Condition_Overload_(Mechanic), Math), so call this once per hit, never
    once per source: a second call raises. The DoT seed takes the same factor: procs are
    generated from the bonused hit (same page, Blast/Electricity/Gas line; G63 extends it
    to Heat, Slash and Toxin as an assumption). Attack-specific DoT parts (Tysis, Stinger)
    are separate attacks with behaviour `none`. Adding ignores Incarnon +base (same page).
    """
    if hit.direct_bonus is not None:
        raise ValueError("direct bonus already applied: pass the summed bonus once")
    seen = direct * hit.direct_base_share if behaviour == DirectBonus.ADDING else direct
    factor = damage_factor(behaviour, hit.damage_multiplier, seen)
    return replace(
        hit,
        direct_bonus=direct,
        damage=scaled(hit.unscaled, factor),
        modded_base=hit.base_total * factor,
        damage_multiplier=factor,
    )

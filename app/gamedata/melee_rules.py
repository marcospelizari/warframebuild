"""gamedata/ schema: melee rules (PLAN G96), built from reference/melee_rules.json; each
number cites its saved wiki line there. Guns never read it."""

from typing import Annotated, Literal

from pydantic import Field

from app.domain.effects import DamageType
from app.gamedata.models import Fraction, Model, Positive


class ComboRules(Model):
    hits_per_tier: Annotated[int, Field(gt=0)]  # consecutive hits per multiplier tier
    max_multiplier: Positive  # reached at max_multiplier - 1 tiers
    # The multiplier scales heavy attacks and slams only, never normal attacks (stated as data
    # so a change of the rule fails loudly in the code that relies on it).
    heavy_only: Literal[True]
    regen_per_s: Positive  # Initial Combo points regained per second after a heavy attack
    efficiency_cap: Fraction  # most Heavy Attack Efficiency counts


class HeavySlamRules(Model):
    damage_multiplier: Positive  # x weapon damage (DE heavySlamRadialDamage is checked on it)
    damage_type: DamageType  # single-element base composition
    edge_damage: Fraction  # damage share at the radius (linear from 1 at the centre)
    cycle_s: Positive  # one small jump-slam (placeholder, owner decision)


class GlaiveThrowRules(Model):
    throw_forced_proc: DamageType  # guaranteed on the thrown glaive's hit


class MeleeArcaneRules(Model):
    doughty_cap: Positive  # most critical multiplier Melee Doughty adds
    doughty_decimals: Annotated[int, Field(ge=0)]  # its bonus is rounded to these
    frozen_stacks: Positive  # Cold stacks of a frozen target (Melee Careen)
    spread_types: list[DamageType]  # statuses Melee Influence spreads
    spread_faction_hits: Annotated[int, Field(ge=1)]  # faction factor on spread damage


class MeleeRules(Model):
    arcanes: MeleeArcaneRules
    combo: ComboRules
    heavy_slam: HeavySlamRules
    glaive_throw: GlaiveThrowRules

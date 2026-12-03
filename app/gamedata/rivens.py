"""gamedata/ schema: riven traits per riven type and the value formula's constants (PLAN G95)."""

from typing import Annotated

from pydantic import Field

from app.domain.mods.rivens import TraitValue
from app.gamedata.models import Effects, Model

Positive = Annotated[float, Field(gt=0)]


class RivenTrait(Model):
    tag: str  # DE trait tag, stable across updates
    name: str  # the trait without its value: Critical Chance, Damage to Corpus
    shown_as: TraitValue  # how its value reads
    coefficient: Positive  # `b`: per rank and scale step, sign dropped (Riven_Mods:997)
    effects: Effects  # parsed at one unit of value (+100%; faction x2)
    curse: bool  # can roll as the negative trait (not elements, punch through: Riven_Mods:1544)


class RivenType(Model):
    """One riven type (Rifle, Shotgun, Pistol): the guns it fits use these traits."""

    name: str
    base_drain: int  # the unveiled riven's, before rank (export-plus)
    compat_class: str | None  # export-plus class of the veiled riven (mod compatibility)
    compatibility_tags: list[str] | None
    incompatibility_tags: list[str] | None
    traits: list[RivenTrait]  # normal pool only: spliced traits are left out (G95)


class RivenShape(Model):
    bonus: Annotated[int, Field(ge=1)]  # positive traits
    curse: Annotated[int, Field(ge=0, le=1)]  # negative traits
    bonus_factor: Positive  # `L` for each positive trait
    curse_factor: Annotated[float, Field(le=0)]  # `L` for the negative trait


class Rivens(Model):
    scale: Positive
    max_rank: Annotated[int, Field(ge=0)]
    shapes: list[RivenShape]
    types: list[RivenType]

"""`GET /api/tiers/{category}`: the tier list of one weapon class (PLAN G92)."""

from typing import Final, Literal

from app.answers.schemas.base import ApiModel
from app.domain.weapons.kinds import Category

# The builds a tier list ranks: Recommended, or Single-target (no Galvanized kill stacks, G100).
TierBuild = Literal["recommended", "single_target"]
RECOMMENDED: Final = "recommended"
SINGLE_TARGET: Final = "single_target"


class TierGun(ApiModel):
    slug: str  # name and picture come from /api/weapons
    kill_time: float  # s: the ranked build's average kill (1 / its score)
    capped: bool  # an enemy outlived the 10 s cap: the rank is less certain
    partial: bool  # one of its Incarnon evolutions is not fully calculated: may rank higher


class Tier(ApiModel):
    name: str  # S, A, … F
    up_to: float | None  # highest kill-time ratio to the fastest gun; None: no limit (F)
    guns: list[TierGun]  # fastest first; may be empty


class TierList(ApiModel):
    release: str
    category: Category
    build: TierBuild = RECOMMENDED
    fastest: float  # s: the class's fastest Recommended kill
    level: int  # the scored enemies' level
    factions: int  # factions the scored enemies come from
    tiers: list[Tier]  # S first

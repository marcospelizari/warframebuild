"""gamedata/ schema: melee weapons (PLAN G96), apart from guns so a melee change keys only
melee (BUILD_ALL_EARLY_STOP.md finding 4)."""

from typing import Annotated

from pydantic import Field

from app.domain.effects import DamageType
from app.domain.polarity import Polarity
from app.gamedata.models import BonusElement, Fraction, ModCategory, Model, NonNegative

Positive = Annotated[float, Field(gt=0)]


class MeleeWeapon(Model):
    unique_name: str
    name: str
    slug: str  # unique across guns and melee (page URLs)
    weapon_class: str  # wiki module `Class` (Sword, Polearm, ...)
    damage: dict[DamageType, Positive]  # per normal hit (DE damagePerShot)
    critical_chance: NonNegative
    critical_multiplier: NonNegative
    status_chance: NonNegative
    attack_speed: Positive  # DE fireRate: normal attacks per second, before mods
    range: Positive  # m (DE range): the swing's reach (G96 crowd)
    follow_through: Fraction  # share kept per next enemy in a strike (Melee:825)
    combo_duration: Positive  # s
    # DE heavy slam: damage on the hit enemy, damage over the radius (3x weapon damage,
    # Melee:686), radius in m before the drop-height bonus (Melee:688).
    heavy_slam_attack: Positive
    heavy_slam_radial_damage: Positive
    heavy_slam_radius: Positive
    # Slam-oriented (G96): DE description, a weapon of its wiki `Family`, or one of its Incarnon
    # evolutions mentions slam. Only these get a slam build.
    slam: bool
    # Built-in regular slots; None: the wiki module does not say (60 rows, 2026-11-16): the
    # forma plan then assumes none and says so. [] = the module lists none.
    polarities: list[Polarity] | None
    stance_polarity: Polarity | None
    mastery_req: int
    riven_disposition: NonNegative
    mod_classes: list[str]  # export-plus parent chain (mod compatibility, G82)
    compatibility_tags: list[str]
    bonus_element: BonusElement | None  # Kuva / Tenet / Coda melee
    incarnon: bool  # Incarnon form not calculated yet (G96)
    texture_location: str | None

    @property
    def mod_category(self) -> ModCategory:
        return ModCategory.MELEE

    @property
    def weapon_type(self) -> str:
        """WFCD type, for an arcane's slot limit (no melee arcane has one)."""
        return "Melee"

"""gamedata/ schema: melee weapons (PLAN G96), apart from guns so a melee change keys only
melee (wiki buildAll/buildAll_04.md finding 4)."""

from typing import Annotated

from pydantic import Field

from app.domain.damage.damage_type import DamageType
from app.domain.mods.polarity import Polarity
from app.domain.weapons.kinds import ModCategory, WeaponType
from app.gamedata.models import (
    Attack,
    BonusElement,
    Effects,
    Fraction,
    Model,
    NonNegative,
    Perk,
)

Positive = Annotated[float, Field(gt=0)]


class GlaiveThrow(Model):
    """A glaive's throw (wiki module attacks, G96): the direct hit on the target, and the
    in-flight explosion, a heavy attack whose Falloff runs from 0 to its radius."""

    throw: Attack
    explosion: Attack

    @property
    def radius(self) -> float:
        assert self.explosion.falloff is not None and self.explosion.falloff.end
        return self.explosion.falloff.end

    @property
    def edge_damage(self) -> float:
        """Damage share at the radius (1 - the Falloff reduction)."""
        assert self.explosion.falloff is not None
        return 1 - (self.explosion.falloff.reduction or 0.0)


class FinisherLoop(Model):
    """Stuns from a perk's Neutral Combo hits, each taking a finisher spread over a radius
    (Obex, PLAN G99 Q4/Q7/Q8; reference/melee_incarnon.json)."""

    stun_perk: str  # the perk whose hits stun
    stun_chance: Fraction  # per enemy hit
    radius: Positive  # m, no falloff
    multiplier: Positive  # x modded weapon damage
    stealth_per_rank: NonNegative  # stealth damage bonus per weapon rank
    element_share: Fraction  # share of elemental and physical mod bonus kept
    attack_speed_cap: Positive  # most attack speed factor the animation takes
    time_s: Positive  # animation time (placeholder until timed)
    damage_perks: dict[str, NonNegative]  # perk -> finisher damage bonus


class SlamField(Model):
    """A damage field left by each heavy slam (Furax): 0% crit, fixed status chance; melee
    damage, elemental and faction mods apply, combo and Slam Damage do not."""

    damage_type: DamageType
    damage_per_s: Positive
    duration_s: Positive
    radius: Positive  # m, range mods do not change it
    status_chance: Fraction


class FormMechanic(Model):
    """The weapon's own Incarnon Form mechanic (reference/melee_incarnon.json): what the
    builds count of it, and the page text saying so."""

    counted: bool  # the mechanic changes the score
    text: str  # shown on the weapon page
    note: str | None  # extra page note (Obex: finisher abilities)
    slam: bool  # a slam weapon through its form
    slam_efficiency: Fraction  # Heavy Attack Efficiency on heavy slams
    slam_field: SlamField | None
    finisher: FinisherLoop | None
    converts: dict[DamageType, DamageType]  # weapon damage converted in form (Ruvox)


class MeleeIncarnon(Model):
    """A melee weapon's Incarnon Form and evolutions (PLAN G99): saved Incarnon_Evolutions or
    the native weapon's page. Builds are always in the form (G99 Q3)."""

    form: Effects  # EVO1 stats: the common part (+100% Melee Damage, Range, ...)
    perks: list[Perk]  # EVO2 and up
    met: dict[str, list[str]]  # perk name -> its conditions counted as met (G99 Q6)
    mechanic: FormMechanic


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
    exilus_polarity: Polarity | None
    stance_polarity: Polarity | None  # stance slot not modelled (G96)
    max_rank: int  # DE maxLevelCap or 30; capacity = 2 x max rank with a catalyst
    mastery_req: int
    riven_disposition: NonNegative
    mod_classes: list[str]  # export-plus parent chain (mod compatibility, G82)
    compatibility_tags: list[str]
    bonus_element: BonusElement | None  # Kuva / Tenet / Coda melee
    incarnon: bool
    evolutions: MeleeIncarnon | None  # None: not Incarnon (refresh fails on one without)
    throw: GlaiveThrow | None  # glaives (module `Class` Glaive): a throw build only
    texture_location: str | None

    @property
    def mod_category(self) -> ModCategory:
        return ModCategory.MELEE

    @property
    def weapon_type(self) -> WeaponType:
        """For an arcane's slot limit (no melee arcane has one)."""
        return WeaponType.MELEE

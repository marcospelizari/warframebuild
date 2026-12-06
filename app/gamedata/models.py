"""gamedata/ schema (E12): one set of models for refresh validation and the app loader."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.damage.damage_type import DamageType
from app.domain.damage.direct_bonus import DirectBonus
from app.domain.enemies.crowd import Footprint
from app.domain.mods.effects import Effect, Support
from app.domain.mods.polarity import Polarity
from app.domain.mods.rarity import Rarity
from app.domain.status.procs import ForcedProc
from app.domain.weapons.fire_rate import Spool
from app.domain.weapons.forms import Form, PerkForm
from app.domain.weapons.kinds import Category, FireTrigger, ModCategory, ShotType, WeaponType


class EntryKind(StrEnum):
    """What a dataset entry is (G151: one owner): change lists, not-modelled lists."""

    WEAPON = "weapon"
    MOD = "mod"
    ARCANE = "arcane"
    PERK = "perk"


# A choice in a build: the search's not-modelled list, the API's.
ChoiceKind = Literal[EntryKind.PERK, EntryKind.MOD, EntryKind.ARCANE]


NonNegative = Annotated[float, Field(ge=0)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Positive = Annotated[float, Field(gt=0)]
Damage = dict[DamageType, NonNegative]
# ISO date (YYYY-MM-DD); compared as text.
IsoDate = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]


class Model(BaseModel):
    # No NaN/inf anywhere: they would poison every later calculation and ranking.
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Falloff(Model):
    start: NonNegative | None = None
    end: NonNegative | None = None
    reduction: NonNegative | None = None


class SpoolDown(Model):
    """`Spool` from reference/fire_overrides.json, with its source."""

    floor: Annotated[float, Field(gt=0, le=1)]
    shots: Annotated[int, Field(ge=1)]
    source: str

    def spool(self) -> Spool:
        return Spool(self.floor, self.shots)


class Attack(Model):
    """One WFCD attack; chances as fractions (WFCD gives percent). Chances may exceed 1."""

    name: str
    fire_rate: Positive | None
    critical_chance: NonNegative
    critical_multiplier: NonNegative
    status_chance: NonNegative
    shot_type: ShotType | None
    damage: Damage
    falloff: Falloff | None = None
    charge_time: NonNegative | None = None
    shot_speed: NonNegative | None = None
    # From the wiki weapon data modules; None = weapon not in the saved modules.
    forced_procs: list[ForcedProc] | None = None
    burst_count: Annotated[int, Field(ge=1)] | None = None
    burst_delay: NonNegative | None = None
    ammo_cost: NonNegative | None = None  # ammo per shot, 0 = none; None = not in the module
    multishot: Positive | None = None  # wiki module; None = not listed
    # Wiki module ExtraHeadshotDmg: -2 = heads hit at 1x, no weak-point bonuses; > 0 = extra
    # headshot factor (Cernos Prime 0.5 -> x1.5; saved Enemy_Body_Parts, Notes).
    extra_headshot: float | None = None
    parent: str | None = None  # wiki AttackParentIndex: the attack this blast belongs to
    # Damage instances per shot: a lingering cloud ticks this many times per shot, each a
    # whole hit (reference/fire_overrides.json `cloud_ticks`, e.g. Pox 4: saved
    # Damage_over_Time:83-84). The 1 s delay before the first tick is not modelled.
    ticks: Annotated[int, Field(ge=1)] = 1
    # Beam damage at the start of the ramp-up (saved Continuous_Weapon) when this attack is a
    # beam: its own Held trigger, or the gun's when the attack has none; None = not a beam.
    beam_ramp_start: Fraction | None = None
    # Own wiki Trigger; None = the gun's (Phenmor Incarnon Form: Auto on a Semi gun).
    trigger: FireTrigger | None = None
    # Fire-rate spool-down while the trigger is held (reference/fire_overrides.json).
    spool_down: SpoolDown | None = None
    # How a Galvanized-style bonus joins this attack's damage (G56): default from the shot
    # type, exceptions from reference/galvanized_behaviour.json.
    direct_bonus: DirectBonus = DirectBonus.ADDING

    @property
    def cloud(self) -> bool:
        """A lingering cloud: it ticks more than once per shot."""
        return self.ticks > 1

    def footprint(self, blast_radius: float = 0.0) -> Footprint | None:
        """Where this attack reaches after `blast_radius` mods; None: no known radius (WFCD
        falloff end)."""
        f = self.falloff
        if f is None or not f.end:
            return None
        grow = 1 + blast_radius
        return Footprint((f.start or 0.0) * grow, f.end * grow, f.reduction or 0.0, self.cloud)


class BonusElement(Model):
    """Kuva/Tenet/Coda progenitor bonus: one of `elements`, up to `max_share` of base damage."""

    elements: list[DamageType]
    max_share: Fraction
    page: str  # saved wiki page title


class Effects(Model):
    """Parsed max-rank effects (step 3) and how far the calculator supports them (R6)."""

    support: Support
    effects: list[Effect]
    unparsed: list[str]  # damage-related text not modelled; empty when support is full
    requires_trigger: FireTrigger | None = None  # the trigger the entry is limited to (SEMI)
    note: str | None = None  # from reference/overrides.json


class Headshot(Model):
    """One form aimed at heads (reference/headshot.json, R5); other forms hit the body."""

    form: Form
    reason: str
    source: str | None  # canonical wiki page title; None = project decision, see `reason`
    flat: bool = False  # heads at 1x, no weak-point bonuses (reference/headshot.json)
    # The weapon's ExtraHeadshotDmg multiplies on top instead of joining the headshot bonuses.
    separate_extra: bool = False


class Weapon(Model):
    unique_name: str
    slug: str
    name: str
    category: Category
    weapon_type: WeaponType
    trigger: FireTrigger
    damage: Damage
    critical_chance: NonNegative
    critical_multiplier: Annotated[float, Field(ge=1)]
    status_chance: NonNegative
    # None = no delay between shots: the charge time alone sets the rate (Lanka; wiki
    # module FireRate = math.huge, saved Fire_Rate). Only on charge weapons.
    fire_rate: Positive | None
    multishot: Positive
    magazine_size: Annotated[int, Field(ge=0)] | None  # None = no magazine (verified)
    reload_time: NonNegative
    mastery_req: Annotated[int, Field(ge=0)]
    riven_disposition: NonNegative  # DE omegaAttenuation
    polarities: list[Polarity]  # built-in regular slots, positions unknown
    exilus_polarity: Polarity | None
    max_rank: int  # DE maxLevelCap or 30; capacity = 2 x max rank with a catalyst
    attacks: list[Attack]
    texture_location: str | None
    # export-plus compatibilityTags (e.g. PROJECTILE, AOE), stored as given; their meaning
    # for mod eligibility is decided in step 8. None = weapon not in the saved export-plus.
    compatibility_tags: list[str] | None
    # Weapon class paths a mod's `compat` may name: the gun, its export-plus parent chain,
    # the classes reference/weapon_classes.json gives its root (G82).
    mod_classes: list[str] = Field(default_factory=list)
    sniper_combo_min: Annotated[int, Field(ge=1)] | None  # saved Sniper_Rifle, wiki module
    no_reload: bool  # shots come straight from the ammo pool (Epitaph), fire_overrides.json
    # Reload replaces one shot interval (Vectis; saved Calculation, Average Sustained DPS).
    reload_replaces_shot: bool
    # Beam damage at the start of the ramp-up (saved Continuous_Weapon); HELD trigger only.
    beam_ramp_start: Fraction | None
    # A full charge fires the whole magazine as one volley (Angstrum; fire_overrides.json).
    full_charge_volley: bool = False
    bonus_element: BonusElement | None  # saved <Family>_Weapons pages
    headshot: list[Headshot] = []  # forms aimed at heads (reference/headshot.json)
    # The primary fire's AoE attacks (names in `attacks`), for the primer's radius and the
    # enemies around the target (pipeline.build.blasts, G49); [] = none known.
    blasts: list[str] = []
    # The primary-fire attacks the primer fires when DE's summary is another mode (Epitaph:
    # the uncharged shot, not the charged one); [] = the scored shot (reference/blasts.json).
    primer_shot: list[str] = []
    # The normal-form shot's parts, each with its own attack stats: the first attack and its
    # AoE children when DE's summary damage is their sum (pipeline.build.shot_parts);
    # [] = DE's summary as one part.
    shot_parts: list[str] = []
    # Highest zoom level's bonus (wiki module Zoom, saved Sniper_Rifle); applies while aiming.
    zoom: Effects | None = None

    @property
    def mod_category(self) -> ModCategory:
        """The mod and arcane slot this gun takes."""
        return self.category.mod_category


class ModSet(Model):
    unique_name: str
    num_upgrades: Annotated[int, Field(ge=1)]
    stats: list[str]
    bonuses: list[Effects]  # index = equipped pieces - 1


class Mod(Model):
    unique_name: str
    name: str
    category: ModCategory
    compat_name: str
    polarity: Polarity | None  # None: a riven advised without a polarity (G95)
    rarity: Rarity
    base_drain: int  # negative for some mods that add capacity
    fusion_limit: Annotated[int, Field(ge=0)]
    is_utility: bool  # DE flag
    exilus: bool  # fits the exilus slot: DE flag or reference/exilus.json (Q30)
    mod_set: str | None
    family: str | None  # V4: mods sharing a family cannot be equipped together
    description: str  # DE rules text not in the stats ("Fire Rate cannot be modified."), or ""
    level_stats: list[list[str]]  # per rank; cleaned free text
    effects: Effects  # max rank
    # export-plus tags a weapon must / must not carry (Sinister Reach needs BEAM), stored as
    # given for step 8. None = mod not in the saved export-plus.
    compatibility_tags: list[str] | None
    incompatibility_tags: list[str] | None
    compat_class: str | None  # export-plus `compat`; None = missing in export-plus
    texture_location: str | None  # DE ExportManifest picture, cached by refresh
    picture: str | None = None  # its cached file name (`gamedata.images`); None: none


class Arcane(Model):
    unique_name: str
    name: str
    category: ModCategory
    weapon_type: WeaponType | None  # slot limited to this weapon type (Shotgun, Bow)
    rarity: Rarity | None
    level_stats: list[list[str]]
    effects: Effects  # max rank
    texture_location: str | None  # DE ExportManifest picture, cached by refresh
    picture: str | None = None  # its cached file name (`gamedata.images`); None: none


class Perk(Model):
    tier: Annotated[int, Field(ge=2, le=5)]
    name: str
    form: PerkForm
    text: list[str]  # wiki description lines (values filled in), then its notes
    effects: Effects


class ModsFile(Model):
    mods: list[Mod]
    sets: list[ModSet]

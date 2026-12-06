"""`/api/melee*`: melee weapons, their stored builds and their tier list (PLAN G98); read-only,
no /calc. Fields are only added."""

from app.answers.schemas.base import ApiModel
from app.answers.schemas.build import ArcaneRef, Assumption, BonusElement, Combat, Slot
from app.answers.schemas.lists import ArcaneItem, ModItem
from app.answers.schemas.tiers import RECOMMENDED, TierBuild
from app.domain.damage.damage_type import DamageType
from app.domain.weapons.kinds import MeleeClass
from app.gamedata.builds import Forma, SearchStatus
from app.gamedata.melee.builds import MeleeMode


class MeleeItem(ApiModel):
    slug: str
    name: str
    weapon_type: MeleeClass
    modes: list[MeleeMode]  # modes with builds, in tab order
    incarnon: bool  # in Incarnon Form; its weapon-specific mechanics not calculated yet (G99)
    progenitor: bool  # Kuva/Tenet/Coda bonus element
    mastery: int
    image: str | None  # /img URL; None when the icon is not cached


class MeleeList(ApiModel):
    dataset_hash: str
    level: int  # the scored enemies' level
    weapons: list[MeleeItem]


class MeleeRef(ApiModel):
    slug: str
    name: str
    weapon_type: MeleeClass


class Crowd(ApiModel):
    enemies: float  # expected enemies hit per attack (Primer density, 1 to 12)
    share: float  # damage over them in first-enemy units (follow-through on normal swings)
    reach: float | None  # m: a normal swing's reach after Range mods
    radius: float | None  # m: the slam's or the glaive explosion's radius
    reached: float  # enemies not struck that Melee Influence's spread reaches (0 without)


class MeleeArsenal(ApiModel):
    """The arsenal's stat screen for the build's mods: normal attack, combo 1x."""

    form: bool  # in Incarnon Form (form stats included)
    damage: dict[DamageType, float]  # not quantized (as in the arsenal)
    combined: dict[DamageType, list[DamageType]]  # combined element in `damage` -> its 2 parts
    total_damage: float
    critical_chance: float
    critical_multiplier: float
    status_chance: float
    attack_speed: float
    range: float  # m


class MeleePerk(ApiModel):
    tier: int  # EVO tier, 2 and up
    name: str


class MeleeBuild(ApiModel):
    """A stored melee build, re-scored by the melee code for its kills and crowd."""

    mode: MeleeMode
    faction: str | None  # None: Recommended (every enemy) or Single-target
    status: SearchStatus
    evaluations: int
    score: float  # stored: 1 / kill time per enemy hit
    kill_time: float  # s: single-target average kill / crowd share (1 / score)
    forma: Forma | None  # None: no layout fits
    slots: list[Slot]
    exilus: Slot | None
    arcane: ArcaneRef | None
    perks: list[MeleePerk]  # chosen Incarnon evolutions, EVO tier order (G99)
    bonus_element: BonusElement | None
    combo: float  # normal: combo multiplier per-combo effects count at; slam, throw: each hit's
    crowd: Crowd
    arsenal: MeleeArsenal
    combat: Combat  # one target: kill time per enemy
    assumptions: list[Assumption]  # what this build's numbers take for granted (G99)


class MeleeModeBuilds(ApiModel):
    mode: MeleeMode
    recommended: MeleeBuild
    factions: dict[str, MeleeBuild]
    # G100: Recommended searched without Galvanized kill stacks, scored that way; None in
    # releases made before it.
    single_target: MeleeBuild | None = None
    # Same mods, exilus and arcane as `recommended`: the page shows no Single-target tab.
    single_target_same: bool = False


class MeleeBuildsResponse(ApiModel):
    release: str
    dataset_hash: str
    weapon: MeleeRef
    incarnon: bool  # in Incarnon Form; its weapon-specific mechanics not calculated yet (G99)
    polarities_unknown: bool  # built-in slot polarities unknown: forma solved as none
    modes: list[MeleeModeBuilds]  # tab order: normal, slam / throw
    mods: list[ModItem]  # every mod in these builds
    arcanes: list[ArcaneItem]  # every arcane in these builds


class MeleeTierRow(ApiModel):
    slug: str  # name and picture come from /api/melee
    mode: MeleeMode  # the mode with the best build of the list's kind
    kill_time: float  # s per enemy hit: that build's 1 / score
    partial: bool  # Incarnon form mechanics not all calculated: may rank higher


class MeleeTier(ApiModel):
    name: str  # S, A, … F
    up_to: float | None  # highest kill-time ratio to the fastest; None: no limit (F)
    weapons: list[MeleeTierRow]  # fastest first; may be empty


class MeleeTierList(ApiModel):
    release: str
    build: TierBuild = RECOMMENDED
    fastest: float  # s per enemy hit
    level: int
    factions: int
    tiers: list[MeleeTier]  # S first

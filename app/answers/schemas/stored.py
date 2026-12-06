"""`GET /api/weapons/{slug}/builds`: a gun's precomputed builds (Q28b); fields are only added."""

from pydantic import Field

from app.answers.schemas.base import ApiModel
from app.answers.schemas.build import Build, WeaponRef
from app.domain.damage.damage_type import DamageType
from app.domain.mods.effects import Support
from app.gamedata.builds import Forma, ShardAdvice, Status
from app.gamedata.models import ChoiceKind


class AuraChoice(ApiModel):
    unique_name: str
    name: str
    score: float  # the build's score with this aura (same metric as `StoredBuild.score`)


class StoredBuild(ApiModel):
    """A precomputed build: its search outcome and the build scored as /calc scores it."""

    status: Status
    search_scope: list[str]  # C6
    evaluations: int
    score: float  # Max: dps.max_score; others: 1 / the objective's combat cost
    forma: Forma | None  # None: no layout fits (flagged, Q6)
    without: dict[str, float]  # F8: score with that mod, exilus or arcane removed
    # G91 suggestions beside the build, never in it; None in releases made before G91.
    shards: ShardAdvice | None = None
    auras: list[AuraChoice] | None = None  # every aura that fits, best first; [] on Primer
    build: Build


class Primer(ApiModel):
    """The Primer build (G49): its score is the extra follow-up damage summed over the
    primed enemies; `without` values are that score too."""

    build: StoredBuild
    boost: float  # follow-up damage multiplier on the target
    area_boost: float  # on an enemy around it (1 without a blast)
    enemies: float  # enemies primed, the target included
    radius: float | None  # m, the blast after radius mods
    status_types: float  # different status types kept up on the target
    assumptions: list[str]


class RivenTrait(ApiModel):
    tag: str  # DE trait tag
    name: str  # "Critical Chance"
    text: str  # at the average roll, as the game shows it ("+178.2% Critical Damage")
    value: float  # signed; percentages as shares, faction damage x(1 + value)
    score: float  # the Recommended build with this trait's riven in the free slot


class RivenAdvice(ApiModel):
    """Riven traits to look for beside the Recommended build (G95): each scored as a riven
    at the average roll, rank 8, in the build's weakest slot (empty, or freed by removing the
    mod that costs least), capacity not checked; only in releases built with --rivens."""

    riven_type: str  # Rifle, Shotgun, Pistol
    replaces: str | None  # name of the mod whose slot the riven takes; None: an empty slot
    slot_free: float  # the Recommended build's score with that slot empty
    positives: list[RivenTrait]  # best first
    negatives: list[RivenTrait]  # least harmful first, beside the best positive


class VariantBuilds(ApiModel):
    element: DamageType | None  # progenitor bonus; None: the gun has none
    max: StoredBuild
    recommended: StoredBuild
    factions: dict[str, StoredBuild]
    denominators: dict[str, float]  # per enemy uniqueName: its faction build's cost (G35)
    primer: Primer | None = None  # None in releases made before it
    riven: RivenAdvice | None = None  # None: release built without --rivens (G95)
    # G100: the Recommended search without Galvanized kill stacks, scored that way (/calc
    # with single_target); None in releases made before it.
    single_target: StoredBuild | None = None
    # Same mods, exilus, arcane and perks as `recommended`: the page shows no Single-target tab.
    single_target_same: bool = False
    single_target_riven: RivenAdvice | None = None  # as `riven`, beside `single_target`
    # G118: the Recommended search with Warframe-state perk conditions met, scored that way
    # (/calc with frame); None for a gun without such a perk and in releases before it.
    frame: StoredBuild | None = None
    frame_same: bool = False  # same picks as `recommended`
    frame_needs: list[str] = Field(
        default_factory=list
    )  # conditions the frame build's perks rely on


class ElementChoice(ApiModel):
    element: DamageType
    rank: int  # 1 = best Recommended search
    searched: float  # Recommended score of the full search with this element (G85)
    what_if: float  # element 1's Recommended mods with this element (G15)
    optimized: bool  # only optimized elements are selectable (C7)


class NotModelled(ApiModel):
    """An entry the gun can use that the search left out: it may make a build stronger (U5)."""

    kind: ChoiceKind
    name: str
    support: Support  # partial or unsupported
    text: list[str]  # the text not calculated, then the modelling note


class BuildsResponse(ApiModel):
    release: str  # release id; also the ETag
    dataset_hash: str
    weapon: WeaponRef
    elements: list[ElementChoice]  # empty without a progenitor bonus
    variants: list[VariantBuilds]  # element 1 first
    not_modelled: list[NotModelled]  # same for every build of the gun
    good_primer: bool = False  # top Primer score with many status types (G49)

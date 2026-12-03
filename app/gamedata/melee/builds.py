"""Schema of a release's melee builds, one file per melee weapon under `melee/` (PLAN G96)."""

from typing import Final, Literal

from pydantic import Field

from app.domain.damage.damage_type import DamageType
from app.gamedata.builds import Forma, SearchedBuild, SearchStatus
from app.gamedata.models import Model

# Melee modes (G151: one owner): every weapon but glaives `normal`, slam-oriented ones `slam`
# beside it, glaives `throw` only.
MeleeMode = Literal["normal", "slam", "throw"]
NORMAL: Final = "normal"
SLAM: Final = "slam"
THROW: Final = "throw"


class MeleeBuild(Model):
    mode: MeleeMode
    faction: str | None  # None: Recommended (every enemy) or Single-target
    element: DamageType | None  # Kuva/Tenet/Coda bonus; None: the weapon has none
    mods: list[str]  # uniqueNames, slot order
    exilus: str | None
    arcane: str | None  # uniqueName
    # Incarnon perk names, one per chosen EVO tier (G99)
    perks: list[str] = Field(default_factory=list)
    score: float  # 1 / melee score (higher is better)
    status: SearchStatus
    evaluations: int
    forma: Forma | None  # None: no layout fits
    # G100: Recommended searched without Galvanized kill stacks; False before it.
    single_target: bool = False
    # G108: its search ended at the evaluation budget; False before G108 (unknown).
    budget_capped: bool = False


class MeleeElementRow(Model):
    mode: MeleeMode
    element: DamageType
    rank: int  # 1 = best Recommended search of the mode
    searched: float  # Recommended score with this element
    recommended: SearchedBuild | None = None  # that search's build (G108); None before G108


class MeleeWeaponBuilds(Model):
    weapon: str  # uniqueName
    slug: str
    polarities_unknown: bool  # the module lists no slot polarities: forma solved as none
    builds: list[MeleeBuild]  # per mode: Recommended, the factions in order, Single-target
    elements: list[MeleeElementRow]  # empty without a bonus element

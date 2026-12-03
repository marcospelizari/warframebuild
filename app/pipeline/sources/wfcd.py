"""WFCD warframe-items JSON (MIT): polarities, class, attacks, falloff, images, arcane slots."""

from pathlib import Path

from app.domain.damage.direct_bonus import DirectBonus
from app.domain.mods.polarity import Polarity
from app.domain.weapons.kinds import ModCategory, ShotType, WeaponType
from app.pipeline.errors import RefreshError
from app.pipeline.sources import Fetched
from app.pipeline.sources.http import PoliteClient

BASE_URL = "https://raw.githubusercontent.com/WFCD/warframe-items/master/data/json"
PRIMARY, SECONDARY, ARCANES = "Primary.json", "Secondary.json", "Arcanes.json"
FILES = (PRIMARY, SECONDARY, ARCANES)

# WFCD arcane `type` -> the gun slot it fits: (category, weapon_type it is limited to).
# WFCD polarity names; "aura" and "universal" are the Any polarity (the wiki's icon for Any is
# "Aura", saved Polarity:17). An unknown name fails the refresh.
POLARITIES: dict[str, Polarity] = {
    "madurai": Polarity.MADURAI,
    "naramon": Polarity.NARAMON,
    "vazarin": Polarity.VAZARIN,
    "zenurik": Polarity.ZENURIK,
    "unairu": Polarity.UNAIRU,
    "umbra": Polarity.UMBRA,
    "aura": Polarity.ANY,
    "universal": Polarity.ANY,
}

WEAPON_ARCANE_TYPES: dict[str, tuple[ModCategory, WeaponType | None]] = {
    "Primary Arcane": (ModCategory.PRIMARY, None),
    "Shotgun Arcane": (ModCategory.PRIMARY, WeaponType.SHOTGUN),
    "Bow Arcane": (ModCategory.PRIMARY, WeaponType.BOW),
    "Secondary Arcane": (ModCategory.SECONDARY, None),
    "Melee Arcane": (ModCategory.MELEE, None),  # G96
}
# Known types that never go on a gun; any other type fails the refresh.
OTHER_ARCANE_TYPES = frozenset(
    {
        "Warframe Arcane",
        "Operator Arcane",
        "Amp Arcane",
        "Zaw Arcane",
        "Kitgun Arcane",
        "Arcane",
    }
)
# WFCD attack shot_type -> the default Galvanized behaviour (saved
# Condition_Overload_(Mechanic): "Direct Damage" excludes radial/AoE damage). An unknown
# shot type fails the refresh.
SHOT_TYPE_DIRECT: dict[ShotType | None, DirectBonus] = {
    ShotType.HIT_SCAN: DirectBonus.ADDING,
    # The catalog lists only discrepant attacks; unlisted ones are adding (saved page,
    # line 195), even though projectiles "tend to" multiply (line 190).
    ShotType.PROJECTILE: DirectBonus.ADDING,
    ShotType.THROWN: DirectBonus.ADDING,  # wiki melee throws (the default before G145)
    None: DirectBonus.ADDING,  # not given: a direct attack
    ShotType.AOE: DirectBonus.NONE,
    ShotType.DOT: DirectBonus.NONE,  # DoT pseudo-attacks (Tysis "Corrosive DoT")
}
# WFCD (and wiki melee) shot type -> ours; an unknown one fails the refresh.
SHOT_TYPES: dict[str, ShotType] = {
    "Hit-Scan": ShotType.HIT_SCAN,
    "Hitscan": ShotType.HIT_SCAN,  # two attacks spell it so
    "Projectile": ShotType.PROJECTILE,
    "AoE": ShotType.AOE,
    "DoT": ShotType.DOT,
    "Thrown": ShotType.THROWN,
}
# WFCD gun `type` -> ours; an unknown one fails the refresh (architecture_02 P1).
WEAPON_TYPES: dict[str, WeaponType] = {
    "Pistol": WeaponType.PISTOL,
    "Dual Pistols": WeaponType.DUAL_PISTOLS,
    "Throwing": WeaponType.THROWING,
    "Rifle": WeaponType.RIFLE,
    "Shotgun": WeaponType.SHOTGUN,
    "Sniper": WeaponType.SNIPER,
    "Bow": WeaponType.BOW,
    "Launcher": WeaponType.LAUNCHER,
}
MAX_BYTES = 32 * 1024 * 1024


def fetch(client: PoliteClient) -> list[Fetched]:
    return [
        Fetched(f"wfcd/{n}", f"{BASE_URL}/{n}", client.get(f"{BASE_URL}/{n}", max_bytes=MAX_BYTES))
        for n in FILES
    ]


def shot_type(value: object, where: str) -> ShotType | None:
    """None: not given (a direct attack)."""
    if value is None:
        return None
    if not isinstance(value, str) or value not in SHOT_TYPES:
        raise RefreshError(f"{where}: unknown shot type {value!r}")
    return SHOT_TYPES[value]


def weapon_type(value: object, weapon: str) -> WeaponType:
    if not isinstance(value, str) or value not in WEAPON_TYPES:
        raise RefreshError(f"{weapon}: unknown WFCD weapon type {value!r}")
    return WEAPON_TYPES[value]


def path(raw_dir: Path, name: str) -> Path:
    """WFCD file `name`'s saved copy (`PRIMARY`, `SECONDARY`, `ARCANES`)."""
    return raw_dir / "wfcd" / name

"""WFCD warframe-items JSON (MIT): polarities, class, attacks, falloff, images, arcane slots."""

from app.domain.direct_bonus import DirectBonus
from app.domain.polarity import Polarity
from app.gamedata.models import ModCategory
from app.pipeline.sources import Fetched
from app.pipeline.sources.http import PoliteClient

BASE_URL = "https://raw.githubusercontent.com/WFCD/warframe-items/master/data/json"
FILES = ("Primary.json", "Secondary.json", "Arcanes.json")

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

WEAPON_ARCANE_TYPES: dict[str, tuple[ModCategory, str | None]] = {
    "Primary Arcane": (ModCategory.PRIMARY, None),
    "Shotgun Arcane": (ModCategory.PRIMARY, "Shotgun"),
    "Bow Arcane": (ModCategory.PRIMARY, "Bow"),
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
SHOT_TYPE_DIRECT: dict[str | None, DirectBonus] = {
    "Hit-Scan": DirectBonus.ADDING,
    "Hitscan": DirectBonus.ADDING,
    # The catalog lists only discrepant attacks; unlisted ones are adding (saved page,
    # line 195), even though projectiles "tend to" multiply (line 190).
    "Projectile": DirectBonus.ADDING,
    None: DirectBonus.ADDING,  # not given: a direct attack
    "AoE": DirectBonus.NONE,
    "DoT": DirectBonus.NONE,  # DoT pseudo-attacks (Tysis "Corrosive DoT")
}
MAX_BYTES = 32 * 1024 * 1024


def fetch(client: PoliteClient) -> list[Fetched]:
    return [
        Fetched(f"wfcd/{n}", f"{BASE_URL}/{n}", client.get(f"{BASE_URL}/{n}", max_bytes=MAX_BYTES))
        for n in FILES
    ]

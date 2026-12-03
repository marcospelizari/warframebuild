"""DE Public Export adapter (T1): LZMA index, hashed manifests, DE encodings."""

import hashlib
import lzma
import re
from pathlib import Path

from app.domain.damage.damage_type import DamageType
from app.domain.mods.polarity import Polarity
from app.domain.weapons.kinds import FireTrigger, ModCategory
from app.gamedata.models import Category
from app.pipeline.errors import RefreshError
from app.pipeline.sources import Fetched
from app.pipeline.sources.http import PoliteClient

BASE_URL = "https://content.warframe.com/PublicExport"
INDEX_URL = f"{BASE_URL}/index_en.txt.lzma"
INDEX_PATH = "de/index_en.txt.lzma"
# The exports read, by their record key; each one's file is `FILE[name]` under cache/raw/de/.
WEAPONS, UPGRADES, ARCANES = "ExportWeapons", "ExportUpgrades", "ExportRelicArcane"
SENTINELS, MANIFEST = "ExportSentinels", "Manifest"
FILE = {
    WEAPONS: "ExportWeapons_en.json",
    UPGRADES: "ExportUpgrades_en.json",
    ARCANES: "ExportRelicArcane_en.json",
    SENTINELS: "ExportSentinels_en.json",
    MANIFEST: "ExportManifest.json",
}
EXPORTS = (
    FILE[WEAPONS],
    FILE[UPGRADES],
    FILE[ARCANES],
    FILE[SENTINELS],
    FILE[MANIFEST],
)
MAX_INDEX_BYTES = 64 * 1024
MAX_INDEX_DECODED = 1024 * 1024  # about 800 bytes today
MAX_EXPORT_BYTES = 64 * 1024 * 1024

# `damagePerShot` is positional (20 slots). Slots 0-14 confirmed against WFCD attack
# data (gas: Cyanex, tau: Haalvu); 15-19 are never set on a gun and are rejected.
DAMAGE_SLOTS: tuple[DamageType, ...] = (
    DamageType.IMPACT,
    DamageType.PUNCTURE,
    DamageType.SLASH,
    DamageType.HEAT,
    DamageType.COLD,
    DamageType.ELECTRICITY,
    DamageType.TOXIN,
    DamageType.BLAST,
    DamageType.RADIATION,
    DamageType.GAS,
    DamageType.MAGNETIC,
    DamageType.VIRAL,
    DamageType.CORROSIVE,
    DamageType.VOID,
    DamageType.TAU,
)
DAMAGE_SLOT_COUNT = 20

# Our category -> DE ExportWeapons `productCategory`, DE ExportUpgrades `type`.
CATEGORIES: dict[Category, tuple[str, str]] = {
    Category.PRIMARY: ("LongGuns", "PRIMARY"),
    Category.SECONDARY: ("Pistols", "SECONDARY"),
}
WEAPON_CATEGORY = {de: ours for ours, (de, _) in CATEGORIES.items()}  # guns only
MELEE_CATEGORY = "Melee"  # DE `productCategory` of melee weapons (pipeline.build.melee)
# Known `productCategory`s that are not guns; any other fails the refresh (architecture_02 P1).
OTHER_CATEGORIES = frozenset(
    {MELEE_CATEGORY, "SpecialItems", "SentinelWeapons", "SpaceGuns", "SpaceMelee", "OperatorAmps"}
)
# Melee weapons are built apart (pipeline.build.melee); their mods share mods.json.
MOD_CATEGORY: dict[str, ModCategory] = {
    "PRIMARY": ModCategory.PRIMARY,
    "SECONDARY": ModCategory.SECONDARY,
    "MELEE": ModCategory.MELEE,
}
UNTYPED_MOD = "---"  # DE `type` of a few gun mods (Sniper Ammo Mutation)
# Known DE mod `type`s that are not weapon mods we build with (None: no type given); any
# other fails the refresh (architecture_02 P1).
OTHER_MOD_TYPES = frozenset(
    {
        None,
        "WARFRAME",
        "AURA",
        "STANCE",
        "SENTINEL",
        "KAVAT",
        "KUBROW",
        "PARAZON",
        "ARCHWING",
        "ARCH-GUN",
        "ARCH-MELEE",
        "HELMINTH CHARGER",
    }
)

# Damage-type markup in stat text -> our type. DE writes `<DT_FIRE_COLOR>` and
# `<DT_FIRE>`; the `_COLOR` suffix is dropped before the lookup. The tag sometimes
# replaces the word ("+30% chance to apply <DT_SLASH_COLOR> on Critical"), so it
# carries data; an unknown DT_ tag fails the refresh.
DAMAGE_TAGS: dict[str, DamageType] = {
    "DT_IMPACT": DamageType.IMPACT,
    "DT_PUNCTURE": DamageType.PUNCTURE,
    "DT_SLASH": DamageType.SLASH,
    "DT_FIRE": DamageType.HEAT,
    "DT_FREEZE": DamageType.COLD,
    "DT_ELECTRICITY": DamageType.ELECTRICITY,
    "DT_POISON": DamageType.TOXIN,
    "DT_EXPLOSION": DamageType.BLAST,
    "DT_RADIATION": DamageType.RADIATION,
    "DT_GAS": DamageType.GAS,
    "DT_MAGNETIC": DamageType.MAGNETIC,
    "DT_VIRAL": DamageType.VIRAL,
    "DT_CORROSIVE": DamageType.CORROSIVE,
    "DT_RADIANT": DamageType.VOID,
    "DT_SENTIENT": DamageType.TAU,
}
# Other words DE writes after a tag for the same type ("<DT_ELECTRICITY_COLOR>Electric").
# DE mod polarity codes (ExportUpgrades `polarity`); an unknown code fails the refresh.
MOD_POLARITIES: dict[str, Polarity] = {
    "AP_ATTACK": Polarity.MADURAI,
    "AP_TACTIC": Polarity.NARAMON,
    "AP_DEFENSE": Polarity.VAZARIN,
    "AP_POWER": Polarity.ZENURIK,  # melee Channel mods (Enduring Strike)
    "AP_WARD": Polarity.UNAIRU,
    "AP_UMBRA": Polarity.UMBRA,  # Sacrificial Steel, Sacrificial Pressure
}
# DE `trigger` -> ours; an unknown trigger fails the refresh (architecture_02 P1).
TRIGGERS: dict[str, FireTrigger] = {
    "AUTO": FireTrigger.AUTO,
    "SEMI": FireTrigger.SEMI,
    "BURST": FireTrigger.BURST,
    "Auto Burst": FireTrigger.AUTO_BURST,  # Battacor
    "CHARGE": FireTrigger.CHARGE,
    "HELD": FireTrigger.HELD,
    "ACTIVE": FireTrigger.ACTIVE,
    "DUPLEX": FireTrigger.DUPLEX,
}
DEFAULT_MAX_RANK = 30  # items without `maxLevelCap` (Mod:156: "normally 30")

DAMAGE_WORDS: dict[DamageType, tuple[str, ...]] = {
    DamageType.ELECTRICITY: ("Electric",),
    DamageType.COLD: ("Freeze",),
}

_UNKNOWN_SIZE = 2**64 - 1
_INDEX_LINE = re.compile(r"(?P<name>Export\w+\.json)!00_[A-Za-z0-9+\-_]{20,30}")


class IndexError_(RuntimeError):
    pass


def decode_index(raw: bytes) -> dict[str, str]:
    """Return {export name: hashed manifest name}.

    DE's .lzma has a declared size but no valid end marker, so a strict decoder
    fails on the last bytes. Decode incrementally and accept the result only when
    at most the final line break is missing and every line is well formed.
    """
    if len(raw) < 13:
        raise IndexError_("index too short")
    declared = int.from_bytes(raw[5:13], "little")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
    out = bytearray()
    for i in range(len(raw)):
        try:
            out += decoder.decompress(raw[i : i + 1])
        except lzma.LZMAError:
            break
        if len(out) > MAX_INDEX_DECODED:
            raise IndexError_(f"index decodes to more than {MAX_INDEX_DECODED} bytes")
    if declared == _UNKNOWN_SIZE:
        if not decoder.eof:
            raise IndexError_("index has no size and no end marker")
    elif not 0 <= declared - len(out) <= 2:
        raise IndexError_(f"index decoded to {len(out)} of {declared} bytes")
    entries: dict[str, str] = {}
    for line in out.decode("utf-8").replace("\r", "").split("\n"):
        if not line:
            continue
        match = _INDEX_LINE.fullmatch(line)
        if not match:
            raise IndexError_(f"malformed index line: {line!r}")
        entries[match["name"]] = line
    missing = [name for name in EXPORTS if name not in entries]
    if missing:
        raise IndexError_(f"index lacks {', '.join(missing)}")
    return entries


def resolve(client: PoliteClient) -> tuple[Fetched, list[Fetched]]:
    """Download the index only; return it and the export URLs (no export data)."""
    index = client.get(INDEX_URL, max_bytes=MAX_INDEX_BYTES)
    entries = decode_index(index)
    exports = [Fetched(f"de/{n}", f"{BASE_URL}/Manifest/{entries[n]}", None) for n in EXPORTS]
    return Fetched(INDEX_PATH, INDEX_URL, index), exports


def fetch(client: PoliteClient) -> list[Fetched]:
    index, exports = resolve(client)
    return [index] + [
        Fetched(e.path, e.url, client.get(e.url, max_bytes=MAX_EXPORT_BYTES)) for e in exports
    ]


def trigger(value: object, weapon: str) -> FireTrigger:
    if not isinstance(value, str) or value not in TRIGGERS:
        raise RefreshError(f"{weapon}: unknown DE trigger {value!r}")
    return TRIGGERS[value]


def path(raw_dir: Path, name: str) -> Path:
    """Export `name`'s saved file (`WEAPONS`, `UPGRADES`, ...)."""
    return raw_dir / "de" / FILE[name]


# DE uniqueName paths (architecture_02 P2): only this adapter reads their structure.
ARCANE_PREFIX = "/Lotus/Upgrades/CosmeticEnhancers/"
PETS = "/Pets/"  # in a companion mod's compat path
_VARIANT = re.compile(r"(?:Expert|SP)(?=Mod$)|(?<=Mod)Expert$")  # Primed / Steel Path variants


def mod_stem(unique_name: str) -> str:
    """A mod id's last part without its variant marks (`...SPMod` -> `...Mod`)."""
    return _VARIANT.sub("", unique_name.rsplit("/", 1)[-1])


def is_arcane(unique_name: str) -> bool:
    return unique_name.startswith(ARCANE_PREFIX)


def is_companion(compat: str | None) -> bool:
    return PETS in (compat or "")


PICTURE_TYPES = {"png": "png", "jpg": "jpg", "jpeg": "jpg"}


def picture_name(unique_name: str, texture_location: str | None) -> str | None:
    """A mod or arcane picture's cached file name: `<16 hex>.<png|jpg>` from a hash of the DE
    id and texture (new picture, new name), or None without a texture of a known type."""
    if not texture_location:
        return None
    ext = PICTURE_TYPES.get(texture_location.split("!", 1)[0].rsplit(".", 1)[-1].lower())
    if ext is None:
        return None
    digest = hashlib.sha256(f"{unique_name}\n{texture_location}".encode()).hexdigest()
    return f"{digest[:16]}.{ext}"

"""The wiki melee data module (`Module:Weapons/data/melee`), saved by hand (T2): what DE
lacks per melee weapon, keyed by `InternalName` = DE uniqueName. Wiki-derived: CC BY-NC-SA
3.0 (NOTICE)."""

from dataclasses import dataclass
from pathlib import Path

from app.domain.polarity import Polarity
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wfcd import POLARITIES
from app.pipeline.sources.wiki_lua import LuaError, parse_module

MODULE = "Module_Weapons_data_melee"
SUFFIX = ".lua"
INCARNON_TRAIT = "Incarnon"  # native Incarnon melee (Genesis ones come from wiki_incarnon)


@dataclass(frozen=True)
class MeleeRow:
    name: str
    weapon_class: str
    polarities: list[Polarity] | None  # None: the row has no Polarities (unknown, not none)
    stance_polarity: Polarity | None
    native_incarnon: bool
    family: str | None = None  # module `Family`: variants of one weapon (slam-oriented, G96)


def load(wiki_dir: Path) -> dict[str, MeleeRow]:
    path = wiki_dir / f"{MODULE}{SUFFIX}"
    try:
        data = parse_module(path.read_text(encoding="utf-8"))
    except (OSError, LuaError) as error:
        raise RefreshError(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise RefreshError(f"{path}: expected a table of weapons")
    out = {}
    for name, row in data.items():
        if not isinstance(row, dict) or not isinstance(row.get("InternalName"), str):
            continue  # an entry without a DE uniqueName cannot be joined
        stance = row.get("StancePolarity")
        out[row["InternalName"]] = MeleeRow(
            name=str(name),
            weapon_class=str(row.get("Class", "")),
            polarities=[_polarity(p, name) for p in row["Polarities"]]
            if "Polarities" in row
            else None,
            stance_polarity=_polarity(stance, name) if stance else None,
            native_incarnon=INCARNON_TRAIT in row.get("Traits", []),
            family=str(row["Family"]) if row.get("Family") else None,
        )
    return out


def _polarity(value: object, weapon: str) -> Polarity:
    key = str(value).lower()
    if key not in POLARITIES:
        raise RefreshError(f"{MODULE} {weapon}: unknown polarity {value!r}")
    return POLARITIES[key]

"""The wiki melee data module (`Module:Weapons/data/melee`), saved by hand (T2): what DE
lacks per melee weapon, keyed by `InternalName` = DE uniqueName. Wiki-derived: CC BY-NC-SA
3.0 (NOTICE)."""

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.domain.damage.damage_type import DamageType
from app.domain.mods.polarity import Polarity
from app.domain.weapons.kinds import MeleeClass
from app.gamedata.melee.weapons import GlaiveThrow
from app.gamedata.models import Attack, Falloff
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wfcd import POLARITIES, SHOT_TYPE_DIRECT, shot_type
from app.pipeline.sources.wiki.lua import LuaError, parse_module
from app.pipeline.sources.wiki.weapon_data import FORCED_PROCS

MODULE = "Module_Weapons_data_melee"
SUFFIX = ".lua"
INCARNON_TRAIT = "Incarnon"  # native Incarnon melee (Genesis ones come from `wiki.incarnon`)
THROW = "Throw"  # the thrown glaive's direct hit
EXPLOSION = "Throw Recall Explosion"  # heavy attack in flight (Glaive_(Weapon_Type):15)


@dataclass(frozen=True)
class MeleeRow:
    name: str
    weapon_class: MeleeClass
    polarities: list[Polarity] | None  # None: the row has no Polarities (unknown, not none)
    stance_polarity: Polarity | None
    native_incarnon: bool
    family: str | None = None  # module `Family`: variants of one weapon (slam-oriented, G96)
    exilus_polarity: Polarity | None = None
    throw: GlaiveThrow | None = None  # glaives only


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
        exilus = row.get("ExilusPolarity")
        out[row["InternalName"]] = MeleeRow(
            name=str(name),
            weapon_class=_class(row.get("Class"), str(name)),
            polarities=[_polarity(p, name) for p in row["Polarities"]]
            if "Polarities" in row
            else None,
            stance_polarity=_polarity(stance, name) if stance else None,
            native_incarnon=INCARNON_TRAIT in row.get("Traits", []),
            family=str(row["Family"]) if row.get("Family") else None,
            exilus_polarity=_polarity(exilus, name) if exilus else None,
            throw=_throw(row, str(name)) if row.get("Class") == MeleeClass.GLAIVE else None,  # G96
        )
    return out


def _class(value: Any, weapon: str) -> MeleeClass:
    try:
        return MeleeClass(value)
    except ValueError:
        raise RefreshError(f"{MODULE} {weapon}: unknown Class {value!r}") from None


def _throw(row: dict[str, Any], weapon: str) -> GlaiveThrow:
    """A glaive's throw and in-flight explosion attacks; both must be in the row."""
    attacks = {a.get("AttackName"): a for a in row.get("Attacks", []) if isinstance(a, dict)}
    missing = [n for n in (THROW, EXPLOSION) if n not in attacks]
    if missing:
        raise RefreshError(f"{MODULE} {weapon}: glaive without attacks {missing}")
    explosion = _attack(attacks[EXPLOSION], weapon)
    falloff = explosion.falloff
    if falloff is None or not falloff.end or falloff.start or falloff.reduction is None:
        raise RefreshError(f"{MODULE} {weapon}: {EXPLOSION} needs a Falloff from 0 to its radius")
    return GlaiveThrow(throw=_attack(attacks[THROW], weapon), explosion=explosion)


def _attack(a: dict[str, Any], weapon: str) -> Attack:
    where = f"{MODULE} {weapon} / {a.get('AttackName')}"
    damage = {}
    for key, value in (a.get("Damage") or {}).items():
        kind = FORCED_PROCS.get(key)
        if not isinstance(kind, DamageType):
            raise RefreshError(f"{where}: unknown damage type {key!r}")
        damage[kind] = float(value)
    procs = a.get("ForcedProcs") or []
    unknown = [p for p in procs if p not in FORCED_PROCS]
    if unknown:
        raise RefreshError(f"{where}: unknown forced procs {unknown}")
    falloff = a.get("Falloff")
    rate = a.get("FireRate")
    if not isinstance(rate, int | float) or not 0 < rate < math.inf:
        raise RefreshError(f"{where}: FireRate must be a finite number > 0")
    shot = shot_type(a.get("ShotType"), where)
    try:
        return Attack(
            name=str(a["AttackName"]),
            fire_rate=float(rate),
            critical_chance=a["CritChance"],
            critical_multiplier=a["CritMultiplier"],
            status_chance=a["StatusChance"],
            shot_type=shot,
            damage=damage,
            falloff=Falloff(
                start=falloff.get("StartRange"),
                end=falloff.get("EndRange"),
                reduction=falloff.get("Reduction"),
            )
            if isinstance(falloff, dict)
            else None,
            forced_procs=[FORCED_PROCS[p] for p in procs],
            # Condition Overload never adds to AoE (Condition_Overload_(Mechanic):826).
            direct_bonus=SHOT_TYPE_DIRECT[shot],
        )
    except (KeyError, ValidationError) as error:
        raise RefreshError(f"{where}: invalid values: {error}") from error


def _polarity(value: object, weapon: str) -> Polarity:
    key = str(value).lower()
    if key not in POLARITIES:
        raise RefreshError(f"{MODULE} {weapon}: unknown polarity {value!r}")
    return POLARITIES[key]

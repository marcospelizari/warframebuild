"""Per-gun input keys for an incremental build-all (G90 U3).

A gun's key hashes everything its search reads: the gun, every mod and arcane that fits it
(with the sets of those mods), its Incarnon perks, the enemies, faction modifiers, the
reference head, the status rules, the Archon Shard buffs and auras that can apply to it,
with `--rivens` the riven traits, plus the calculator version and the budget. A gun whose
key matches the current release's copies its builds from there; any other gun is searched
again. `gun_parts` keeps the same inputs in parts (G170), so the next run can tell which
changed: the shared ones, a gun's own, or single mods and arcanes.
"""

import hashlib
import json
from collections.abc import Sequence

from pydantic import BaseModel

from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.fight.candidates import arcane_fits, fits

INPUTS = "inputs.json"
PARTS = "input_parts.json"  # `gun_parts` (G170)
# GameData fields: read whole by every gun's search (hashed whole), filtered per gun below,
# or never read by the search. A test fails when a new field is in none of them.
SHARED = ("enemies", "factions", "reference_head", "status_rules")
# Filtered to what can apply to the gun, like mods: a melee-only row rebuilds no gun.
PER_GUN = frozenset({"weapons", "mods", "arcanes", "incarnon", "archon_shards", "auras"})
WITH_RIVENS = "rivens"  # hashed only when build-all runs the riven advice (G95)
HASHED = PER_GUN | set(SHARED) | {WITH_RIVENS}
# provenance, name joins; melee weapons and rules: melee's own key; `frame`, `single_target`:
# view switches, off on loaded data (the frame perk effects are hashed with `incarnon`)
NOT_READ = frozenset({"meta", "joins", "melee", "melee_rules", "frame", "single_target"})
# Pictures are not search inputs: a new picture must not rebuild a gun.
_SKIP = {"texture_location"}


def gun_keys(data: GameData, calculator: str, budget: int, rivens: bool = False) -> dict[str, str]:
    """`rivens` False: the riven data is not read, so it is not hashed either."""
    extra = [WITH_RIVENS, dumped(data.rivens)] if rivens else []
    shared = digest([calculator, budget, *(dumped(getattr(data, f)) for f in SHARED), *extra])
    sets = {s.unique_name: s for s in data.mods.sets}
    keys = {}
    stored = {i.unique_name: i for i in data.incarnon}  # frame-marked effects kept (G118)
    for gun in data.weapons:
        mods = sorted((m for m in data.mods.mods if fits(gun, m)), key=lambda m: m.unique_name)
        used_sets = sorted({m.mod_set for m in mods if m.mod_set})
        arcanes = sorted(
            (a for a in data.arcanes if arcane_fits(gun, a)), key=lambda a: a.unique_name
        )
        incarnon = stored.get(gun.unique_name)
        shards = {
            shard.value: [dumped(b) for b in buffs if gun.category.value in b.weapons]
            for shard, buffs in sorted(data.archon_shards.buffs.items())
        }
        keys[gun.slug] = digest(
            [
                shared,
                dumped(gun),
                dumped(mods),
                dumped([sets[s] for s in used_sets if s in sets]),
                dumped(arcanes),
                dumped(incarnon) if incarnon else None,
                shards,
                dumped(data.auras.for_weapon(gun.weapon_type)),
            ]
        )
    return keys


class Parts(BaseModel):
    shared: str
    guns: dict[str, str]  # slug -> its own inputs
    items: dict[str, str]  # mod or arcane unique name -> its inputs


def gun_parts(data: GameData, calculator: str, budget: int, rivens: bool = False) -> Parts:
    """`gun_keys`' inputs in parts: the shared ones, each gun's own (its record, Incarnon,
    Archon Shard buffs and auras) and each mod (with its set) and arcane."""
    extra = [WITH_RIVENS, dumped(data.rivens)] if rivens else []
    shared = digest([calculator, budget, *(dumped(getattr(data, f)) for f in SHARED), *extra])
    sets = {s.unique_name: s for s in data.mods.sets}
    stored = {i.unique_name: i for i in data.incarnon}
    own = {}
    for gun in data.weapons:
        incarnon = stored.get(gun.unique_name)
        shards = {
            shard.value: [dumped(b) for b in buffs if gun.category.value in b.weapons]
            for shard, buffs in sorted(data.archon_shards.buffs.items())
        }
        own[gun.slug] = digest(
            [
                dumped(gun),
                dumped(incarnon) if incarnon else None,
                shards,
                dumped(data.auras.for_weapon(gun.weapon_type)),
            ]
        )
    items = {
        m.unique_name: digest([dumped(m), dumped(sets[m.mod_set]) if m.mod_set in sets else None])
        for m in data.mods.mods
    } | {a.unique_name: digest([dumped(a)]) for a in data.arcanes}
    return Parts(shared=shared, guns=own, items=dict(sorted(items.items())))


def fitting(data: GameData, gun: Weapon) -> set[str]:
    """The mods and arcanes `gun` can take (`gun_parts` items)."""
    mods = {m.unique_name for m in data.mods.mods if fits(gun, m)}
    return mods | {a.unique_name for a in data.arcanes if arcane_fits(gun, a)}


def dumped(value: BaseModel | Sequence[BaseModel]) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", exclude=_SKIP & set(type(value).model_fields))
    return [dumped(v) for v in value]


def digest(parts: list[object]) -> str:
    text = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]

"""Read side of gamedata/: the loader the app and the pipeline share (E12).

A dataset is valid only when its files match meta.json's dataset_hash and its
schema version is the one this code reads.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from pydantic import TypeAdapter

from app.domain.mods.archon_shards import ArchonShards
from app.domain.mods.auras import Auras
from app.domain.status.rules import StatusRules
from app.gamedata.enemies import Enemy, FactionModifiers, ReferenceHead
from app.gamedata.frame_perks import without_frame
from app.gamedata.images import PictureKind
from app.gamedata.incarnon import Incarnon
from app.gamedata.melee.rules import MeleeRules
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.meta import Join, Meta
from app.gamedata.models import Arcane, Mod, ModSet, ModsFile, Weapon
from app.gamedata.rivens import Rivens

DATA_FILES = (
    "weapons.json",
    "mods.json",
    "arcanes.json",
    "joins.json",
    "incarnon.json",
    "reference_head.json",
    "enemies.json",
    "factions.json",
    "status_rules.json",
    "archon_shards.json",
    "auras.json",
    "rivens.json",
    "melee.json",
    "melee_rules.json",
)


DERIVED_KEPT = 4  # `per_data` copies kept


@dataclass(frozen=True)
class GameData:
    meta: Meta
    weapons: list[Weapon]
    mods: ModsFile
    arcanes: list[Arcane]
    joins: list[Join]
    incarnon: list[Incarnon]
    reference_head: ReferenceHead
    enemies: list[Enemy]
    factions: list[FactionModifiers]
    status_rules: StatusRules
    archon_shards: ArchonShards
    auras: Auras
    rivens: Rivens
    melee: list[MeleeWeapon]
    melee_rules: MeleeRules
    frame: bool = False  # Warframe-state perk effects counted as met (frame build, G118)
    single_target: bool = False  # one-target fights, no crowd damage (Single-target, G100)

    @cached_property
    def weapon_by_slug(self) -> dict[str, Weapon]:
        return {w.slug: w for w in self.weapons}

    @cached_property
    def melee_by_slug(self) -> dict[str, MeleeWeapon]:
        return {m.slug: m for m in self.melee}

    @cached_property
    def enemy_level(self) -> int:
        """The level builds are scored at (the highest of the scored enemies)."""
        return max(e.level for e in self.enemies)

    @cached_property
    def incarnon_by_id(self) -> dict[str, Incarnon]:
        """Perks as scored: frame-marked effects only when `frame` (G118)."""
        return {i.unique_name: i if self.frame else without_frame(i) for i in self.incarnon}

    @cached_property
    def set_by_id(self) -> dict[str, ModSet]:
        return {s.unique_name: s for s in self.mods.sets}

    @cached_property
    def arcane_by_id(self) -> dict[str, Arcane]:
        return {a.unique_name: a for a in self.arcanes}

    @cached_property
    def mod_by_id(self) -> dict[str, Mod]:
        return {m.unique_name: m for m in self.mods.mods}

    @cached_property
    def picture_names(self) -> dict[PictureKind, frozenset[str]]:
        """Per kind: the picture file names /img may serve (S2)."""

        def names(items: list[Mod] | list[Arcane]) -> frozenset[str]:
            return frozenset(i.picture for i in items if i.picture)

        return {"mods": names(self.mods.mods), "arcanes": names(self.arcanes)}


def dataset_hash(payloads: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name in sorted(payloads):
        digest.update(name.encode() + b"\0" + payloads[name] + b"\0")
    return digest.hexdigest()[:16]


def load(gamedata_dir: Path) -> GameData:
    def read(name: str) -> bytes:
        return (gamedata_dir / name).read_bytes()

    raw_meta = json.loads(read("meta.json"))
    version = raw_meta.get("schema_version") if isinstance(raw_meta, dict) else None
    expected = Meta.model_fields["schema_version"].default
    if version != expected:
        raise ValueError(f"{gamedata_dir}: schema version {version}, this code reads {expected}")
    meta = Meta.model_validate(raw_meta)
    payloads = {name: read(name) for name in DATA_FILES}
    if dataset_hash(payloads) != meta.dataset_hash:
        raise ValueError(f"{gamedata_dir}: files do not match meta.json dataset_hash")
    return GameData(
        meta=meta,
        weapons=TypeAdapter(list[Weapon]).validate_json(payloads["weapons.json"]),
        mods=ModsFile.model_validate_json(payloads["mods.json"]),
        arcanes=TypeAdapter(list[Arcane]).validate_json(payloads["arcanes.json"]),
        joins=TypeAdapter(list[Join]).validate_json(payloads["joins.json"]),
        incarnon=TypeAdapter(list[Incarnon]).validate_json(payloads["incarnon.json"]),
        reference_head=ReferenceHead.model_validate_json(payloads["reference_head.json"]),
        enemies=TypeAdapter(list[Enemy]).validate_json(payloads["enemies.json"]),
        factions=TypeAdapter(list[FactionModifiers]).validate_json(payloads["factions.json"]),
        status_rules=StatusRules.model_validate_json(payloads["status_rules.json"]),
        archon_shards=ArchonShards.model_validate_json(payloads["archon_shards.json"]),
        auras=Auras.model_validate_json(payloads["auras.json"]),
        rivens=Rivens.model_validate_json(payloads["rivens.json"]),
        melee=TypeAdapter(list[MeleeWeapon]).validate_json(payloads["melee.json"]),
        melee_rules=MeleeRules.model_validate_json(payloads["melee_rules.json"]),
    )


def per_data(make: Callable[[GameData], GameData]) -> Callable[[GameData], GameData]:
    """`make` kept per `GameData` object (the last `DERIVED_KEPT`): a derived copy is made
    once per data, not per search."""
    kept: dict[int, tuple[GameData, GameData]] = {}

    def derived(data: GameData) -> GameData:
        hit = kept.get(id(data))
        if hit is not None and hit[0] is data:  # held: its id is not reused
            return hit[1]
        out = make(data)
        if len(kept) >= DERIVED_KEPT:
            kept.clear()
        kept[id(data)] = (data, out)
        return out

    return derived

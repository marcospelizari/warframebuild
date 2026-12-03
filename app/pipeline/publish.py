"""Write side of gamedata/: deterministic JSON, staged write, validated swap (E12).

The swap, its lock and crash recovery are `staged`'s.
"""

import datetime
import json
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from app.domain.mods.effects import Support
from app.domain.weapons.kinds import ModCategory
from app.gamedata.changes import read_changes, read_snapshot
from app.gamedata.meta import Meta, SourceRecord
from app.gamedata.models import Category, Model, ModsFile
from app.gamedata.store import dataset_hash, load
from app.pipeline import staged
from app.pipeline.build import Dataset
from app.pipeline.staged import StoreError as StoreError


def backup_dir(gamedata_dir: Path) -> Path:
    return staged.Slot.beside(gamedata_dir).backup


def dump(value: object) -> bytes:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    elif isinstance(value, list):
        value = [v.model_dump(mode="json") if isinstance(v, BaseModel) else v for v in value]
    return (json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode()


def write(
    dataset: Dataset,
    sources: list[SourceRecord],
    gamedata_dir: Path,
    previous: Meta | None,
    today: str | None = None,
    beside: Callable[[Meta], dict[str, Model]] | None = None,
) -> Meta:
    """Stage, re-load through the models, then swap in. On failure gamedata/ stays as it was.

    `beside` gives files written next to the dataset, outside its hash (snapshot, changes).
    """
    payloads = {
        "weapons.json": dump(dataset.weapons),
        "mods.json": dump(ModsFile(mods=dataset.mods, sets=dataset.mod_sets)),
        "arcanes.json": dump(dataset.arcanes),
        "joins.json": dump(dataset.joins),
        "incarnon.json": dump(dataset.incarnon),
        "reference_head.json": dump(dataset.reference_head),
        "enemies.json": dump(dataset.enemies),
        "factions.json": dump(dataset.factions),
        "status_rules.json": dump(dataset.status_rules),
        "archon_shards.json": dump(dataset.archon_shards),
        "auras.json": dump(dataset.auras),
        "rivens.json": dump(dataset.rivens),
        "melee.json": dump(dataset.melee),
        "melee_rules.json": dump(dataset.melee_rules),
    }
    digest = dataset_hash(payloads)
    fetched = max((s.retrieved for s in sources if not s.path.startswith("wiki/")), default="")
    counts = {"weapons": len(dataset.weapons)}
    counts |= {c.value: sum(w.category == c for w in dataset.weapons) for c in Category}
    counts |= {
        "excluded_weapons": len(dataset.excluded_weapons),
        "melee_weapons": len(dataset.melee),
        "excluded_melee": len(dataset.excluded_melee),
        "mods": len(dataset.mods),
        "mod_sets": len(dataset.mod_sets),
        "arcanes": len(dataset.arcanes),
        "incarnon_weapons": len(dataset.incarnon),
        "enemies": len(dataset.enemies),
        "factions": len(dataset.factions),
    }
    counts |= {
        f"arcanes_{c.value}": sum(a.category == c for a in dataset.arcanes) for c in ModCategory
    }
    for kind, entries in (("mods", dataset.mods), ("arcanes", dataset.arcanes)):
        counts |= {
            f"{kind}_{level.value}": sum(e.effects.support == level for e in entries)
            for level in Support
        }
    perks = [p for i in dataset.incarnon for p in i.perks]
    counts |= {f"perks_{s.value}": sum(p.effects.support == s for p in perks) for s in Support}
    meta = Meta(
        dataset_hash=digest,
        game_update=dataset.game_update,
        fetched=fetched,
        changed_on=_changed_on(previous, digest, today or datetime.date.today().isoformat()),
        sources=sorted(sources, key=lambda s: s.path),
        counts=counts,
        excluded_weapons=dataset.excluded_weapons,
        excluded_melee=dataset.excluded_melee,
        denied_mods=dataset.denied_mods,
    )
    payloads["meta.json"] = dump(meta)
    for name, model in (beside(meta) if beside else {}).items():
        payloads[name] = dump(model)

    def fill(staging: Path) -> None:
        for name, data in payloads.items():
            (staging / name).write_bytes(data)

    def validate(staging: Path) -> None:  # the app must be able to read what was written
        load(staging)
        read_snapshot(staging)
        read_changes(staging)

    staged.swap_in(staged.Slot.beside(gamedata_dir), fill, validate)
    return meta


def _changed_on(previous: Meta | None, digest: str, today: str) -> str:
    """Date of the refresh that first produced this dataset, never moving backwards.

    The refresh date, not the download date: an offline rebuild of old downloads
    with new rules still changes the data today.
    """
    if previous is None:
        return today
    if previous.dataset_hash == digest:
        return previous.changed_on
    return max(today, previous.changed_on)

"""Raw sources -> validated gamedata models. Reads files, returns models, writes nothing."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.domain.mods.archon_shards import ArchonShards
from app.domain.mods.auras import Auras
from app.domain.status.rules import StatusRules
from app.gamedata.enemies import Enemy, FactionModifiers, ReferenceHead
from app.gamedata.incarnon import Incarnon
from app.gamedata.melee.rules import MeleeRules
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.meta import Exclusion, Join
from app.gamedata.models import Arcane, Mod, ModSet, Weapon
from app.gamedata.rivens import Rivens
from app.pipeline.build import (
    arcanes,
    archon_shards,
    auras,
    blasts,
    enemies,
    headshot,
    incarnon,
    melee,
    mods,
    rivens,
    shot_parts,
    status_rules,
    weapon_classes,
    weapon_tags,
    weapons,
)
from app.pipeline.build.direct_bonus import DirectBonusTable
from app.pipeline.build.effects import Overrides, SwitchedOff
from app.pipeline.build.fire import FireOverrides
from app.pipeline.build.gaps import Established, Gaps
from app.pipeline.build.inputs import as_list, records, reference
from app.pipeline.build.melee import incarnon as melee_incarnon
from app.pipeline.build.melee import rules as melee_rules
from app.pipeline.errors import RefreshError
from app.pipeline.sources import de_export, export_plus, load_json
from app.pipeline.sources import wfcd as wfcd_files
from app.pipeline.sources.wiki import damage_types as wiki_damage_types
from app.pipeline.sources.wiki import enemies as wiki_enemies
from app.pipeline.sources.wiki import incarnon as wiki_incarnon
from app.pipeline.sources.wiki import incarnon_gauge as wiki_gauge
from app.pipeline.sources.wiki import local as wiki_local
from app.pipeline.sources.wiki import melee as wiki_melee
from app.pipeline.sources.wiki import progenitor as wiki_progenitor
from app.pipeline.sources.wiki import weapon_data as wiki_weapon_data

__all__ = ["Dataset", "build"]


@dataclass(frozen=True)
class Dataset:
    weapons: list[Weapon]
    excluded_weapons: list[Exclusion]
    mods: list[Mod]
    mod_sets: list[ModSet]
    denied_mods: dict[str, int]
    arcanes: list[Arcane]
    joins: list[Join]
    game_update: str | None
    incarnon: list[Incarnon]
    reference_head: ReferenceHead
    enemies: list[Enemy]
    factions: list[FactionModifiers]
    status_rules: StatusRules
    archon_shards: ArchonShards
    auras: Auras
    rivens: Rivens
    melee: list[MeleeWeapon]  # PLAN G96
    excluded_melee: list[Exclusion]  # no row in the wiki melee module
    melee_rules: MeleeRules  # combo and heavy slam numbers (G96)
    overrides_off: list[SwitchedOff]  # entry text changed since written (U2)
    excluded_arcanes: list[Exclusion]  # new arcanes with incomplete data (U8)
    blast_missing: list[str]  # guns with an AoE attack no wiki module links (G49)
    split_left: list[str]  # guns whose first attack's children are not split off
    auras_changed: list[str]  # aura rows left out: DE's aura changed or is gone (G91)


def build_enemies(
    raw_dir: Path, reference_dir: Path, titles: dict[str, str], level: int | None = None
) -> tuple[list[Enemy], list[FactionModifiers]]:
    """Representative enemies at `reference/enemies.json`'s level, or at `level`."""
    table = reference(reference_dir / "enemies.json")
    if level is not None:
        table = {**table, "level": level}
    return enemies.build(
        table,
        reference(reference_dir / "enemy_scaling.json"),
        wiki_enemies.load(raw_dir / "wiki"),
        wiki_damage_types.load(raw_dir / "wiki"),
        (raw_dir / "wiki/Enemy_Body_Parts.wikitext").read_text(encoding="utf-8").splitlines(),
        titles,
    )


def build(raw_dir: Path, reference_dir: Path, established: Established | None = None) -> Dataset:
    """`established` guns and arcanes must build; new ones with incomplete data are excluded
    with a reason (U7/U8). None: every entry must build."""
    gun_gaps = Gaps(established.weapons if established else None)
    arcane_gaps = Gaps(established.arcanes if established else None)
    wfcd = [
        *as_list(load_json(wfcd_files.path(raw_dir, wfcd_files.PRIMARY))),
        *as_list(load_json(wfcd_files.path(raw_dir, wfcd_files.SECONDARY))),
    ]
    wfcd_arcanes = as_list(load_json(wfcd_files.path(raw_dir, wfcd_files.ARCANES)))
    plus = export_plus.load(raw_dir)
    overrides = Overrides(reference(reference_dir / "overrides.json"))
    tag_rows = reference(reference_dir / weapon_tags.FILE)
    weapon_tags_all, weapon_parents = weapon_tags.fill(tag_rows, plus)
    manifest = _export(raw_dir, de_export.MANIFEST)
    textures = {m["uniqueName"]: m.get("textureLocation") for m in manifest}
    module = wiki_weapon_data.load(raw_dir / "wiki")
    gun_list, excluded, joins = weapons.build(
        _export(raw_dir, de_export.WEAPONS),
        wfcd,
        textures,
        FireOverrides.load(reference(reference_dir / "fire_overrides.json")),
        weapon_tags_all,
        module,
        DirectBonusTable.load(reference(reference_dir / "galvanized_behaviour.json")),
        wiki_progenitor.load(raw_dir / "wiki"),
        overrides,
        gun_gaps,
    )
    gun_list = weapon_classes.apply(
        reference(reference_dir / weapon_classes.FILE), gun_list, weapon_parents, gun_gaps
    )
    weapon_tags.check_known(
        tag_rows,
        {w.unique_name for w in gun_list} | {e.unique_name for e in excluded} | gun_gaps.ids,
    )
    upgrades = load_json(de_export.path(raw_dir, de_export.UPGRADES))
    mod_list, sets, denied = mods.build(
        upgrades,
        reference(reference_dir / "mod_filter.json"),
        overrides,
        reference(reference_dir / "mod_families.json"),
        reference(reference_dir / "exilus.json"),
        plus,
        textures,
    )
    arcane_list = arcanes.build(
        _export(raw_dir, de_export.ARCANES),
        wfcd_arcanes,
        overrides,
        textures,
        arcane_gaps,
    )
    left_out = frozenset(e.unique_name for e in excluded)  # by hand (G171) or by category
    saved_pages = wiki_local.pages(reference_dir)
    native = wiki_incarnon.native_stems(saved_pages)
    raw_perks = wiki_incarnon.load(raw_dir / "wiki", native)
    gauges = wiki_gauge.load(raw_dir / "wiki", incarnon.gun_blocks(raw_perks, gun_list), native)
    perks = incarnon.build(
        raw_perks,
        gun_list,
        overrides,
        reference(reference_dir / "main_attack.json"),
        gun_gaps,
        gauges,
        module,
        left_out,
    )
    gun_names = {w.name for w in gun_list} | {e.name for e in excluded}
    gun_list = [w for w in gun_list if w.unique_name not in gun_gaps.ids]
    titles = {p.stem: p.title for p in saved_pages}
    gun_list, head = headshot.apply(
        reference(reference_dir / "headshot.json"),
        gun_list,
        {i.unique_name for i in perks},
        titles,
        gun_gaps.ids | left_out,
    )
    gun_list, blast_missing = blasts.apply(
        reference(reference_dir / blasts.FILE), gun_list, perks, gun_gaps.ids | left_out
    )
    gun_list, split_left = shot_parts.apply(gun_list, perks)
    enemy_list, factions = build_enemies(raw_dir, reference_dir, titles)
    rules = status_rules.build(reference(reference_dir / status_rules.FILE), titles)
    shards = archon_shards.build(reference(reference_dir / archon_shards.FILE), titles)
    aura_list, auras_changed = auras.build(
        reference(reference_dir / auras.FILE),
        records(upgrades, de_export.UPGRADES),
        {w.weapon_type for w in gun_list},
        titles,
    )
    evolutions: dict[str, list[str]] = {}
    for p in raw_perks:
        if p.tier != wiki_incarnon.FORM_TIER:
            evolutions.setdefault(p.weapon.casefold(), []).extend(p.lines)
    melee_numbers = melee_rules.build(reference(reference_dir / melee_rules.FILE), titles)
    melee_list, melee_out = melee.build(
        _export(raw_dir, de_export.WEAPONS),
        wiki_melee.load(raw_dir / "wiki"),
        reference(reference_dir / weapon_classes.FILE),
        weapon_tags_all,
        weapon_parents,
        textures,
        wiki_progenitor.load(raw_dir / "wiki"),
        evolutions,
        {w.slug for w in gun_list},
        melee_numbers.heavy_slam,
    )
    melee_list = melee_incarnon.apply(
        raw_perks,
        melee_list,
        overrides,
        reference(reference_dir / melee_incarnon.FILE),
        titles,
        frozenset(e.unique_name for e in melee_out),
    )
    melee_names = {w.name for w in melee_list} | {e.name for e in melee_out}
    incarnon.check_owners(raw_perks, gun_names | melee_names)
    melee.check_mods_fit(mod_list, melee_list)
    riven_types = rivens.build(
        reference(reference_dir / rivens.FILE), records(upgrades, de_export.UPGRADES), plus, titles
    )
    overrides.check_all_used(gun_gaps.ids | arcane_gaps.ids)
    _check_arcane_classes(arcane_list, gun_list)
    if not gun_list or not mod_list or not arcane_list:
        raise RefreshError(
            f"empty dataset: {len(gun_list)} weapons, {len(mod_list)} mods, "
            f"{len(arcane_list)} arcanes"
        )
    return Dataset(
        gun_list,
        sorted(excluded + gun_gaps.excluded, key=lambda e: e.unique_name),
        mod_list,
        sets,
        denied,
        arcane_list,
        joins,
        weapons.game_update(wfcd),
        perks,
        head,
        enemy_list,
        factions,
        rules,
        shards,
        aura_list,
        riven_types,
        melee_list,
        melee_out,
        melee_numbers,
        overrides.switched_off,
        arcane_gaps.excluded,
        blast_missing,
        split_left,
        auras_changed,
    )


def _check_arcane_classes(arcane_list: list[Arcane], gun_list: list[Weapon]) -> None:
    """A class-limited arcane (Shotgun Vendetta) must fit at least one gun: the link is
    two WFCD strings, and a renamed class would otherwise fit nothing silently."""
    classes = {(w.mod_category, w.weapon_type) for w in gun_list}
    unmatched = [
        f"{a.name} ({a.weapon_type})"
        for a in arcane_list
        if a.weapon_type is not None and (a.category, a.weapon_type) not in classes
    ]
    if unmatched:
        raise RefreshError(f"arcanes limited to a weapon type no gun has: {unmatched}")


def _export(raw_dir: Path, name: str) -> list[dict[str, Any]]:
    return records(load_json(de_export.path(raw_dir, name)), name)

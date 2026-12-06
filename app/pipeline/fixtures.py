"""`wfb fixtures`: trim cache/raw/ DE, WFCD and export-plus data for tests/fixtures/raw/.

Wiki pages are never copied: saved copies stay private (G23); tests create stubs.
"""

import json
import shutil
from pathlib import Path
from typing import Any

from app.pipeline import staged
from app.pipeline.sources import de_export, export_plus, load_json, wfcd

WEAPONS = (
    "Angstrum",  # full charge fires the whole magazine (fire_overrides.json)
    "Braton Prime",  # Incarnon, AoE attack
    "Burston Prime",  # burst trigger
    "Convectrix",  # beam with its own ramp-up start (fire_overrides.json)
    "Coda Pox",  # lingering cloud ticks (fire_overrides.json), Coda bonus element
    "Cyanex",  # gas damage slot
    "Embolist",  # beam with its own ramp-up start
    "Epitaph",  # no reload between shots; forced procs per attack
    "Epitaph Prime",  # no reload between shots (own page)
    "Grimoire",  # slug collision (two entries)
    "Haalvu",  # tau damage slot
    "Kuva Hind",  # Kuva, burst
    "Laetum",  # native Incarnon
    "Lanka",  # fire rate 0: no delay between shots (wiki module)
    "Lex Prime",  # secondary
    "Nataruk",  # bow; reload from the wiki module (fire_overrides.json)
    "Phage",  # beam with its own ramp-up start
    "Pox",  # lingering cloud ticks (fire_overrides.json)
    "Prisma Angstrum",  # full charge fires the whole magazine
    "Sirocco",  # Drifter weapon -> excluded by category
    "Sonicor",  # attacks differ from DE summary
    "Strun Wraith",  # shotgun, falloff
    "Vectis",  # reload replaces one shot interval
    "Vectis Prime",
    # Melee (G96)
    "Skana Prime",  # sword, polarities, Genesis Incarnon
    "Glaive Prime",  # glaive: its own mod class root
    "Tenet Exec",  # Tenet bonus element
    "Skiajati",  # Umbra slots
)
MOD_NAMES = (
    "Serration",  # normal + beginner + intermediate
    "Split Chamber",  # normal + non-Primed Expert copy
    "Split Flights",  # joined to Split Chamber (Split_Flights:46)
    "Primed Cryo Rounds",  # Primed under /Expert/
    "Point Strike",
    "Vital Sense",
    "Hornet Strike",
    "Barrel Diffusion",
    "Galvanized Aptitude",
    "Hunter Munitions",
    "Vigilante Armaments",  # set member
    "Rifle Riven Mod",  # no levelStats; the unveiled entry has the riven traits
    "Pistol Riven Mod",
    "Shotgun Riven Mod",
    "Comet Rounds",  # Conclave only
    "Double Tap",  # Conclave mod allowed: works outside Conclave
    "Semi-Rifle Cannonade",  # rules in DE description
    "Sniper Ammo Mutation",  # DE type `---`, category from compat name Sniper
    "Charged Chamber",  # typed PRIMARY mod with compat name Sniper
    "Primed Chamber",  # joined to Charged Chamber (mod_families.json)
    "Rifle Aptitude",  # joined to Galvanized Aptitude (mod_families.json)
    "Critical Delay",  # joined to Point Strike (mod_families.json)
    "Critical Deceleration",  # joined to Blunderbuss
    "Blunderbuss",
    "Creeping Bullseye",  # joined to Pistol Gambit
    "Pistol Gambit",
    "Mending Shot",  # joined to Thunderbolt (saved Mod/Compatibility)
    "Thunderbolt",
    "Rifle Amp",  # aura (aura_buffs.json)
    "Corrosive Projection",  # aura changing the enemy
    # Melee (G96)
    "Blood Rush",
    "Condition Overload",
    "Pressure Point",  # two DE entries: one denied (mod_filter.json)
    "Quick Return",  # glaive-only
    "Sacrificial Steel",  # Umbra polarity, set
    "True Steel",  # joined to Sacrificial Steel (Sacrificial_Steel:49)
    "Sacrificial Pressure",
    "Enduring Strike",  # Zenurik polarity (DE AP_POWER)
    "Fury",  # incompatibility tag NO_ATTACK_SPEED
    "Berserker Fury",  # joined to Fury (saved Mod/Compatibility)
    "Reflex Coil",
    "Galvanized Reflex",  # joined to Reflex Coil (Galvanized_Reflex)
    "Melee Elementalist",
    "Galvanized Elementalist",  # joined to Melee Elementalist (Galvanized_Elementalist)
)
ARCANE_NAMES = (
    "Primary Merciless",
    "Secondary Deadhead",
    "Shotgun Vendetta",  # slot limited to shotguns
    "Arcane Energize",  # Warframe arcane, not a gun slot
    "Melee Influence",  # melee arcane (G96)
)


def write(raw_dir: Path, out_dir: Path) -> None:
    """Build in a sibling staging folder; the old fixtures are replaced only on success."""
    staged.swap_in(
        staged.Slot.beside(out_dir),
        lambda staging: _write(raw_dir, staging),
        job="fixtures write",
        keep_failed=False,
    )


def _write(raw_dir: Path, out_dir: Path) -> None:
    (out_dir / "de").mkdir(parents=True)
    (out_dir / "wfcd").mkdir()
    (out_dir / export_plus.DIR).mkdir()

    weapons = load_json(de_export.path(raw_dir, de_export.WEAPONS))
    assert isinstance(weapons, dict)
    de_weapons = _pick(weapons[de_export.WEAPONS], WEAPONS)
    ids = {w["uniqueName"] for w in de_weapons}
    _save(de_export.path(out_dir, de_export.WEAPONS), {de_export.WEAPONS: de_weapons})

    upgrades = load_json(de_export.path(raw_dir, de_export.UPGRADES))
    assert isinstance(upgrades, dict)
    mods = [_lean(m) for m in _pick(upgrades[de_export.UPGRADES], MOD_NAMES)]
    sets = {m["modSet"] for m in mods if m.get("modSet")}
    _save(
        de_export.path(out_dir, de_export.UPGRADES),
        {
            de_export.UPGRADES: mods,
            "ExportModSet": [s for s in upgrades["ExportModSet"] if s["uniqueName"] in sets],
        },
    )

    arcanes = load_json(de_export.path(raw_dir, de_export.ARCANES))
    assert isinstance(arcanes, dict)
    _save(
        de_export.path(out_dir, de_export.ARCANES),
        {de_export.ARCANES: _pick(arcanes[de_export.ARCANES], ARCANE_NAMES)},
    )

    manifest = load_json(de_export.path(raw_dir, de_export.MANIFEST))
    assert isinstance(manifest, dict)
    _save(
        de_export.path(out_dir, de_export.MANIFEST),
        {de_export.MANIFEST: [m for m in manifest[de_export.MANIFEST] if m["uniqueName"] in ids]},
    )
    _save(de_export.path(out_dir, de_export.SENTINELS), {de_export.SENTINELS: []})
    shutil.copyfile(raw_dir / "de/index_en.txt.lzma", out_dir / "de/index_en.txt.lzma")

    for name in (wfcd.PRIMARY, wfcd.SECONDARY):
        data = load_json(wfcd.path(raw_dir, name))
        assert isinstance(data, list)
        _save(wfcd.path(out_dir, name), [w for w in data if w["uniqueName"] in ids])
    wfcd_arcanes = load_json(wfcd.path(raw_dir, wfcd.ARCANES))
    assert isinstance(wfcd_arcanes, list)
    _save(wfcd.path(out_dir, wfcd.ARCANES), _pick(wfcd_arcanes, ARCANE_NAMES))

    mod_ids = {m["uniqueName"] for m in mods}
    for name, keep in ((export_plus.WEAPONS, ids), (export_plus.UPGRADES, mod_ids)):
        data = load_json(raw_dir / export_plus.DIR / name)
        assert isinstance(data, dict)
        if name == export_plus.WEAPONS:
            keep = _with_parents(keep, data)
        _save(out_dir / export_plus.DIR / name, {u: _lean(e) for u, e in data.items() if u in keep})


def _lean(entry: dict[str, Any]) -> dict[str, Any]:
    """Without riven unlock challenges: large and read by nothing."""
    return {k: v for k, v in entry.items() if k != "availableChallenges"}


def _with_parents(ids: set[str], weapons: dict[str, Any]) -> set[str]:
    """The guns plus the export-plus entries of their parent chains (mod classes, G82)."""
    out = set(ids)
    for uid in ids:
        parent = weapons.get(uid, {}).get("parentName")
        while parent in weapons and parent not in out:
            out.add(parent)
            parent = weapons[parent].get("parentName")
    return out


def _pick(items: list[dict[str, Any]], names: tuple[str, ...]) -> list[dict[str, Any]]:
    picked = [i for i in items if i.get("name") in names]
    missing = set(names) - {i["name"] for i in picked}
    if missing:
        raise ValueError(f"fixture names not found: {sorted(missing)}")
    return picked


def _save(path: Path, data: object) -> None:
    path.write_text(
        json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )

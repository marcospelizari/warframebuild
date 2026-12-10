import json
from dataclasses import replace
from typing import Any

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.mods.polarity import Polarity
from app.domain.weapons import compatibility
from app.domain.weapons.kinds import MeleeClass, ModCategory
from app.gamedata.melee.rules import HeavySlamRules
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Mod
from app.gamedata.store import GameData, load
from app.optimize.fight.candidates import fits
from app.pipeline.build import melee
from app.pipeline.errors import RefreshError
from app.pipeline.refresh import Paths, run
from app.pipeline.sources.wiki.melee import MeleeRow

SKANA = "/Lotus/Weapons/Tenno/Melee/LongSword/SkanaPrime"


@pytest.fixture
def refreshed(paths: Paths) -> Paths:
    run(paths, offline=True, fetch_images=False)
    return paths


def _fits(w: MeleeWeapon, m: Mod) -> bool:
    return compatibility.fits(
        w.mod_classes, w.compatibility_tags, m.compat_class, m.compatibility_tags,
        m.incompatibility_tags,
    )  # fmt: skip


def test_refresh_builds_melee_weapons_apart_from_guns(refreshed: Paths) -> None:
    data = load(refreshed.gamedata)
    by_name = {w.name: w for w in data.melee}
    assert set(by_name) == {"Glaive Prime", "Skana Prime", "Skiajati", "Tenet Exec"}
    skana = by_name["Skana Prime"]
    assert (skana.weapon_class, skana.attack_speed, skana.range) == ("Sword", 1.0, 2.5)
    assert skana.follow_through == pytest.approx(0.6)  # Melee:827
    assert skana.polarities == [Polarity.MADURAI, Polarity.NARAMON]
    assert by_name["Tenet Exec"].polarities is None  # no Polarities field: unknown, not none
    assert by_name["Skiajati"].polarities == [Polarity.UMBRA, Polarity.UMBRA]
    assert not {w.slug for w in data.melee} & {w.slug for w in data.weapons}
    glaive = by_name["Glaive Prime"].throw
    assert glaive is not None and skana.throw is None  # module Class Glaive only
    assert (glaive.explosion.damage, glaive.radius) == ({DamageType.BLAST: 592.0}, 4.8)
    assert (skana.max_rank, by_name["Tenet Exec"].max_rank) == (30, 40)  # DE maxLevelCap
    assert data.meta.counts["melee_weapons"] == 4


def test_melee_mods_fit_their_weapons_only(refreshed: Paths) -> None:
    data = load(refreshed.gamedata)
    mods = {m.name: m for m in data.mods.mods if m.category == ModCategory.MELEE}
    by_name = {w.name: w for w in data.melee}
    assert all(_fits(w, mods["Blood Rush"]) for w in data.melee)
    assert [w.name for w in data.melee if _fits(w, mods["Quick Return"])] == ["Glaive Prime"]
    assert mods["Enduring Strike"].polarity == Polarity.ZENURIK  # DE AP_POWER
    assert mods["Sacrificial Steel"].polarity == Polarity.UMBRA
    assert not any(fits(g, mods["Blood Rush"]) for g in data.weapons)  # gun pool unchanged
    assert _fits(by_name["Skana Prime"], mods["Fury"])  # no NO_ATTACK_SPEED weapon


def test_one_pressure_point_and_families_never_mix_guns_and_melee(refreshed: Paths) -> None:
    data = load(refreshed.gamedata)
    melee_mods = [m for m in data.mods.mods if m.category == ModCategory.MELEE]
    assert [m.name for m in melee_mods].count("Pressure Point") == 1  # mod_filter.json
    assert all(m.family.startswith("melee:") for m in melee_mods if m.family)
    assert not any(
        (m.family or "").startswith("melee:") for m in data.mods.mods if m not in melee_mods
    )


def _row(name: str) -> MeleeRow:
    return MeleeRow(name, MeleeClass.SWORD, [], None, native_incarnon=False)


def _de(uid: str, name: str) -> dict[str, Any]:
    raw = json.loads(
        '{"damagePerShot": [1, 2, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],'
        '"criticalChance": 0.2, "criticalMultiplier": 2, "procChance": 0.2, "fireRate": 1,'
        '"range": 2.5, "followThrough": 0.6, "comboDuration": 5, "masteryReq": 0,'
        '"omegaAttenuation": 1.2, "productCategory": "Melee", "description": "",'
        '"heavySlamAttack": 8, "heavySlamRadialDamage": 18, "heavySlamRadius": 7}'
    )
    out: dict[str, Any] = raw | {"uniqueName": uid, "name": name}
    return out


SLAM = HeavySlamRules(damage_multiplier=3, damage_type=DamageType.BLAST, edge_damage=0.7, cycle_s=1)
CLASSES = {"category": {"melee": {"classes": ["/Base"]}}, "roots": {}, "all": {"classes": []}}


def test_a_weapon_without_a_module_row_or_export_plus_entry_is_left_out() -> None:
    records = [_de(f"/W{i}", f"W{i}") for i in range(20)]
    rows = {f"/W{i}": _row(f"W{i}") for i in range(19)}  # /W19: no module row
    tags: dict[str, list[str]] = {f"/W{i}": [] for i in range(18)}  # /W18: not in export-plus
    found, out = melee.build(records, rows, CLASSES, tags, {}, {}, {}, {}, set(), SLAM)
    assert len(found) == 18
    assert {e.name: e.reason for e in out} == {"W19": melee.NO_ROW, "W18": melee.NO_TAGS}
    assert found[0].mod_classes == sorted({found[0].unique_name, "/Base"})


def test_a_broken_module_or_a_slug_clash_stops_the_refresh() -> None:
    records = [_de(f"/W{i}", f"W{i}") for i in range(10)]
    tags: dict[str, list[str]] = {f"/W{i}": [] for i in range(10)}
    with pytest.raises(RefreshError, match="re-save Module:Weapons/data/melee"):
        melee.build(records, {"/W0": _row("W0")}, CLASSES, tags, {}, {}, {}, {}, set(), SLAM)
    rows = {f"/W{i}": _row(f"W{i}") for i in range(10)}
    with pytest.raises(RefreshError, match="repeat gun slugs"):
        melee.build(records, rows, CLASSES, tags, {}, {}, {}, {}, {"w3"}, SLAM)


def test_a_player_melee_mod_that_fits_nothing_stops_the_refresh(refreshed: Paths) -> None:
    data = load(refreshed.gamedata)
    blood_rush = next(m for m in data.mods.mods if m.name == "Blood Rush")
    lost = blood_rush.model_copy(update={"compat_class": "/Lotus/Weapons/Tenno/Melee/NewClass"})
    with pytest.raises(RefreshError, match="fit no melee weapon"):
        melee.check_mods_fit([lost], data.melee)
    unsaved = lost.model_copy(update={"compat_class": None, "compatibility_tags": None})
    melee.check_mods_fit([unsaved], data.melee)  # not in export-plus yet: listed, not fatal (G56)


def test_slam_oriented_from_description_family_or_evolutions() -> None:
    """G96: the DE description, an Incarnon evolution, or a weapon of the same module
    `Family` mentions slam."""
    records = [_de(f"/W{i}", f"W{i}") for i in range(10)]
    records[0]["description"] = "Heavy SLAM sends shockwaves."
    rows = {f"/W{i}": _row(f"W{i}") for i in range(10)}
    rows["/W0"] = replace(rows["/W0"], family="Pair")
    rows["/W1"] = replace(rows["/W1"], family="Pair")  # same family as W0
    rows["/W3"] = replace(rows["/W3"], family="Other")
    tags: dict[str, list[str]] = {f"/W{i}": [] for i in range(10)}
    evolutions = {"w2": ["On Slam Kill: +20% Damage"]}
    found, _ = melee.build(records, rows, CLASSES, tags, {}, {}, {}, evolutions, set(), SLAM)
    assert sorted(w.name for w in found if w.slam) == ["W0", "W1", "W2"]
    assert next(w for w in found if w.name == "W2").incarnon


def test_slam_flag_on_the_committed_data(gamedata: GameData) -> None:
    assert sorted(w.name for w in gamedata.melee if w.slam) == sorted(
        [
            "Sampotes", "Tenet Exec", "Volnus", "Volnus Prime", "Arca Titron", "Sarofang",
            "Sarofang Prime", "Vitrica", "Keratinos", "Ruvox", "Mire", "Coda Mire", "Magistar",
            "Sancti Magistar", "Praedos",
            # Through their Incarnon Form (reference/melee_incarnon.json, PLAN G99).
            "Furax", "MK1-Furax", "Furax Wraith", "Sibear",
        ]
    )  # fmt: skip


def test_heavy_slam_damage_off_its_rule_stops_the_refresh() -> None:
    """DE heavy slam damage must be 3x weapon damage (Melee:686)."""
    records = [_de(f"/W{i}", f"W{i}") for i in range(10)]
    records[4]["heavySlamRadialDamage"] = 24
    rows = {f"/W{i}": _row(f"W{i}") for i in range(10)}
    tags: dict[str, list[str]] = {f"/W{i}": [] for i in range(10)}
    with pytest.raises(RefreshError, match="W4: heavy slam damage 24"):
        melee.build(records, rows, CLASSES, tags, {}, {}, {}, {}, set(), SLAM)

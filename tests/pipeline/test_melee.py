import json
from typing import Any

import pytest

from app.domain import compatibility
from app.domain.polarity import Polarity
from app.gamedata.melee import MeleeWeapon
from app.gamedata.models import Mod, ModCategory
from app.gamedata.store import load
from app.optimize.candidates import fits
from app.pipeline.build import melee
from app.pipeline.errors import RefreshError
from app.pipeline.refresh import Paths, run
from app.pipeline.sources.wiki_melee import MeleeRow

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
    return MeleeRow(name, "Sword", [], None, native_incarnon=False)


def _de(uid: str, name: str) -> dict[str, Any]:
    raw = json.loads(
        '{"damagePerShot": [1, 2, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],'
        '"criticalChance": 0.2, "criticalMultiplier": 2, "procChance": 0.2, "fireRate": 1,'
        '"range": 2.5, "followThrough": 0.6, "comboDuration": 5, "masteryReq": 0,'
        '"omegaAttenuation": 1.2, "productCategory": "Melee"}'
    )
    out: dict[str, Any] = raw | {"uniqueName": uid, "name": name}
    return out


CLASSES = {"category": {"melee": {"classes": ["/Base"]}}, "roots": {}, "all": {"classes": []}}


def test_a_weapon_without_a_module_row_or_export_plus_entry_is_left_out() -> None:
    records = [_de(f"/W{i}", f"W{i}") for i in range(20)]
    rows = {f"/W{i}": _row(f"W{i}") for i in range(19)}  # /W19: no module row
    tags: dict[str, list[str]] = {f"/W{i}": [] for i in range(18)}  # /W18: not in export-plus
    found, out = melee.build(records, rows, CLASSES, tags, {}, {}, {}, set(), set())
    assert len(found) == 18
    assert {e.name: e.reason for e in out} == {"W19": melee.NO_ROW, "W18": melee.NO_TAGS}
    assert found[0].mod_classes == sorted({found[0].unique_name, "/Base"})


def test_a_broken_module_or_a_slug_clash_stops_the_refresh() -> None:
    records = [_de(f"/W{i}", f"W{i}") for i in range(10)]
    tags: dict[str, list[str]] = {f"/W{i}": [] for i in range(10)}
    with pytest.raises(RefreshError, match="re-save Module:Weapons/data/melee"):
        melee.build(records, {"/W0": _row("W0")}, CLASSES, tags, {}, {}, {}, set(), set())
    rows = {f"/W{i}": _row(f"W{i}") for i in range(10)}
    with pytest.raises(RefreshError, match="repeat gun slugs"):
        melee.build(records, rows, CLASSES, tags, {}, {}, {}, set(), {"w3"})


def test_a_player_melee_mod_that_fits_nothing_stops_the_refresh(refreshed: Paths) -> None:
    data = load(refreshed.gamedata)
    blood_rush = next(m for m in data.mods.mods if m.name == "Blood Rush")
    lost = blood_rush.model_copy(update={"compat_class": "/Lotus/Weapons/Tenno/Melee/NewClass"})
    with pytest.raises(RefreshError, match="fit no melee weapon"):
        melee.check_mods_fit([lost], data.melee)

import json
from pathlib import Path
from typing import Any

import pytest

from app.domain.damage.damage_type import DamageType
from app.gamedata.store import GameData
from app.pipeline.build import build
from app.pipeline.build.melee import rules as melee_rules
from app.pipeline.errors import RefreshError
from app.pipeline.refresh import Paths
from app.pipeline.sources.wiki import local as wiki_local

ROOT = Path(__file__).resolve().parents[2]


def _table() -> dict[str, Any]:
    return json.loads((ROOT / "reference" / melee_rules.FILE).read_text())  # type: ignore[no-any-return]


def _titles() -> dict[str, str]:
    return {p.stem: p.title for p in wiki_local.pages(ROOT / "reference")}


def test_refresh_builds_the_committed_rules(paths: Paths, gamedata: GameData) -> None:
    rules = build(paths.raw, paths.reference).melee_rules
    assert rules == gamedata.melee_rules
    assert (rules.combo.hits_per_tier, rules.combo.max_multiplier) == (20, 12)  # Melee_Combo:88
    assert rules.combo.regen_per_s == 40  # Melee_Combo:135
    slam = rules.heavy_slam
    assert (slam.damage_multiplier, slam.damage_type, slam.edge_damage) == (
        3,
        DamageType.BLAST,
        0.7,
    )  # Melee:65, :686, :688
    assert slam.cycle_s == 1.0  # placeholder decision
    assert rules.glaive_throw.throw_forced_proc == DamageType.IMPACT  # Glaive_(Weapon_Type):13


def test_rows_need_a_verified_date_and_saved_page_sources() -> None:
    table = _table()
    del table["combo"]["source"]
    with pytest.raises(RefreshError, match="combo: `source`"):
        melee_rules.build(table, _titles())
    table = _table()
    table["heavy_slam"]["source"] = ["Unsaved_Page:3"]
    with pytest.raises(RefreshError, match="Unsaved_Page:3"):
        melee_rules.build(table, _titles())
    table = _table()
    del table["glaive_throw"]["source"]
    with pytest.raises(RefreshError, match="glaive_throw: `source`"):
        melee_rules.build(table, _titles())
    table = _table()
    del table["heavy_slam"]["verified"]
    with pytest.raises(RefreshError, match="heavy_slam: `verified`"):
        melee_rules.build(table, _titles())


def test_the_slam_cycle_states_its_decision() -> None:
    table = _table()
    table["slam_cycle"]["decision"] = " "
    with pytest.raises(RefreshError, match="slam_cycle: `decision`"):
        melee_rules.build(table, _titles())


def test_normal_attacks_never_take_the_combo_multiplier() -> None:
    """Melee_Combo:13: a change of this rule fails the refresh, not the scores silently."""
    table = _table()
    table["combo"]["heavy_only"] = False
    with pytest.raises(RefreshError, match="heavy_only"):
        melee_rules.build(table, _titles())

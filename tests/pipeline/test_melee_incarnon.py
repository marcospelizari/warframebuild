import json
from pathlib import Path
from typing import Any

import pytest

from app.domain.mods.effects import Operation, Stat, Support
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.store import GameData, load
from app.pipeline.build.effects import Overrides
from app.pipeline.build.melee import incarnon as melee_incarnon
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wiki.incarnon import FORM_TIER, genesis

# The shape of the saved Incarnon_Evolutions Bo block (:445-541), cut to three rows.
BO_STUB = """{{CustomCollapsible|Bo|Bo|expand=false|notlist=true}}
{| class="wikitable sortable stickyHeader"
|-
! class=unsortable colspan="3" | Evolution
! class=unsortable | {{Weapon|Mk1-Bo}}
! class=unsortable | {{Weapon|Bo Prime}}
! class=unsortable | Notes
|-
! EVO1
| Incarnon Form [[File:x.png|64px|center]]
|
*Reach '''6x''' Combo and then [[Melee#Heavy Attack|Heavy Attack]] to activate Incarnon Form.
*Incarnon form increases Range and Heavy Attack Efficiency.
**'''+100%''' Melee Damage
**'''+4''' Range
**'''+20%''' to Bullet Jump
| style="text-align:center;" colspan="2" | -
| style="text-align:center" | -
|-
! colspan="3" | Evolution Challenge !! colspan="3" | Complete a solo mission
|-
! rowspan="2" | EVO2
| '''Stalwart Oak'''
|
*Increase Base Damage by '''+X'''.
*With Armor over '''450''':
**'''+30''' Parry Angle
| style="text-align:center" | X = 90
| style="text-align:center" | X = 34
| style="text-align:center" | -
|-
! rowspan="1" | EVO3
| '''Orokin Reach'''
|
*'''+0.5''' Range
| colspan="2" style="text-align:center" | -
| style="text-align:center" | -
|}
{{CustomCollapsible/End}}
"""


ROOT = Path(__file__).resolve().parents[2]
TITLES = {"Incarnon_Evolutions": "Incarnon_Evolutions", "Melee": "Melee"}


def _row(name: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "scoring": "stats",
        "mechanic": "Increases Range and Heavy Attack Efficiency.",
        "text": "No mechanic of its own.",
        "source": ["Incarnon_Evolutions:459-462"],
        "verified": "2026-11-19",
        **extra,
    }


def _table(*weapons: MeleeWeapon) -> dict[str, Any]:
    return {"weapons": {w.unique_name: _row(w.name) for w in weapons}}


def _bo(gamedata: GameData) -> MeleeWeapon:
    bo = next(w for w in gamedata.melee if w.name == "Bo Prime")
    return bo.model_copy(update={"evolutions": None})


def test_form_row_keeps_only_its_stat_lines() -> None:
    form = next(r for r in genesis(BO_STUB) if r.tier == FORM_TIER and r.weapon == "Bo Prime")
    assert form.lines == ["+100% Melee Damage", "+4 Range", "+20% to Bullet Jump"]


def test_form_and_perks_join_by_casefolded_name(gamedata: GameData) -> None:
    """Wiki "Mk1-Bo" is DE's "MK1-Bo" (G99); each variant gets its own values."""
    bo = _bo(gamedata)
    mk1 = bo.model_copy(update={"name": "MK1-Bo", "unique_name": "mk1"})
    joined = melee_incarnon.apply(
        genesis(BO_STUB), [bo, mk1], Overrides({}), _table(bo, mk1), TITLES
    )
    by_name = {w.name: w.evolutions for w in joined}
    prime, first = by_name["Bo Prime"], by_name["MK1-Bo"]
    assert prime is not None and first is not None
    assert prime.form.support == Support.FULL
    assert [(e.stat, e.value) for e in prime.form.effects] == [
        (Stat.DAMAGE, 1.0),
        (Stat.RANGE, 4.0),
    ]
    oak = {p.name: p for p in prime.perks}["Stalwart Oak"]
    assert [(e.stat, e.value, e.operation) for e in oak.effects.effects] == [
        (Stat.DAMAGE, 34.0, Operation.BASE)
    ]
    assert prime.met == {"Stalwart Oak": ["With Armor over 450"]}
    assert first.perks[0].effects.effects[0].value == 90.0


def test_incarnon_melee_without_its_rows_fails(gamedata: GameData) -> None:
    with pytest.raises(RefreshError, match="Bo Prime"):
        melee_incarnon.apply([], [_bo(gamedata)], Overrides({}), _table(_bo(gamedata)), TITLES)


def test_mechanic_rows_match_the_incarnon_melee(gamedata: GameData) -> None:
    """One row per Incarnon melee weapon: a missing or a stray row fails."""
    bo = _bo(gamedata)
    stray = {"weapons": {**_table(bo)["weapons"], "/Lotus/Nothing": _row("Nothing")}}
    tables: list[dict[str, Any]] = [{"weapons": {}}, stray]
    for table in tables:
        with pytest.raises(RefreshError, match=r"melee_incarnon\.json"):
            melee_incarnon.apply(genesis(BO_STUB), [bo], Overrides({}), table, TITLES)


def test_scoring_fields_only_on_scored_rows(gamedata: GameData) -> None:
    bo = _bo(gamedata)
    table = {"weapons": {bo.unique_name: _row(bo.name, slam=True)}}
    with pytest.raises(RefreshError, match="not scored"):
        melee_incarnon.apply(genesis(BO_STUB), [bo], Overrides({}), table, TITLES)


def test_a_scored_slam_row_makes_a_slam_weapon(gamedata: GameData) -> None:
    """Furax and Sibear are slam weapons through their form (owner, PLAN G99 2026-11-19)."""
    bo = _bo(gamedata).model_copy(update={"slam": False})
    table = {"weapons": {bo.unique_name: _row(bo.name, scoring="scored", slam=True)}}
    (joined,) = melee_incarnon.apply(genesis(BO_STUB), [bo], Overrides({}), table, TITLES)
    assert joined.slam
    assert joined.evolutions is not None and joined.evolutions.mechanic.counted


def test_reference_has_one_row_per_incarnon_melee() -> None:
    """Against the committed gamedata/ (the test slice keeps a few melee weapons); rows of
    excluded weapons stay (MK1, G171)."""
    table = json.loads((ROOT / "reference" / melee_incarnon.FILE).read_text())
    rows = table["weapons"]
    data = load(ROOT / "gamedata")
    excluded = {e.unique_name for e in data.meta.excluded_melee}
    assert {u: r["name"] for u, r in rows.items() if u not in excluded} == {
        w.unique_name: w.name for w in data.melee if w.incarnon
    }
    assert len(rows) == 28
    slams = {w.name for w in data.melee if w.slam}
    assert {"Furax", "Furax Wraith", "Sibear"} <= slams

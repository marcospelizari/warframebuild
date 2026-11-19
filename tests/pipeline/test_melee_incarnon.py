import pytest

from app.domain.effects import Operation, Stat, Support
from app.gamedata.melee import MeleeWeapon
from app.gamedata.store import GameData
from app.pipeline.build import melee_incarnon
from app.pipeline.build.effects import Overrides
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wiki_incarnon import FORM_TIER, genesis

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
    joined = melee_incarnon.apply(genesis(BO_STUB), [bo, mk1], Overrides({}))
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
        melee_incarnon.apply([], [_bo(gamedata)], Overrides({}))

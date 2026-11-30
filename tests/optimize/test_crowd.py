from dataclasses import replace

import pytest

from app.domain.effects import DamageType
from app.gamedata.models import Mod, Weapon
from app.gamedata.store import GameData
from app.optimize.combat import combat
from app.optimize.crowd import AreaTicks, aoe_parts, crowd_combat
from app.optimize.loadout import Loadout, loadout
from app.optimize.scoring import combat_objective, combat_of, max_objective
from app.optimize.shot import Form
from app.optimize.single_target import single_target


def _gun(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _mods(data: GameData, weapon: Weapon, names: list[str]) -> list[Mod]:
    return [
        next(m for m in data.mods.mods if m.name == n and m.category == weapon.mod_category)
        for n in names
    ]


def _lo(data: GameData, gun: str, mods: list[str], form: Form | None = None) -> Loadout:
    w = _gun(data, gun)
    inc = data.incarnon_by_id.get(w.unique_name)
    return loadout(w, _mods(data, w, mods), None, inc, form=form, sets=data.set_by_id)


def _one(data: GameData) -> GameData:
    return replace(data, single_target=True)


GAS = ["Serration", "Hellfire", "Infected Clip", "Split Chamber"]
ELECTRICITY = ["Serration", "Stormbringer", "Split Chamber"]
BLAST = ["Serration", "Hellfire", "Cryo Rounds", "Split Chamber"]
PLAIN = ["Serration", "Split Chamber", "Point Strike", "Vital Sense"]


def test_no_area_damage_scores_exactly_as_one_target(gamedata: GameData) -> None:
    lo = _lo(gamedata, "Soma Prime", PLAIN)
    assert aoe_parts(lo) is None
    one = combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    many = crowd_combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    assert many.score == one.score and many.factions == one.factions
    assert all(r.crowd is None for r in many.enemies)


def _weak(data: GameData) -> GameData:
    """Enemies a 4-mod build kills: Blast stacks detonate on death (Blast_Damage:23, :65)."""
    enemies = [
        e.model_copy(update={"health": e.health / 50, "shield": e.shield / 50})
        for e in data.enemies
    ]
    return replace(data, enemies=enemies)


@pytest.mark.parametrize("mods", [GAS, ELECTRICITY, BLAST], ids=["gas", "electricity", "blast"])
def test_area_statuses_raise_recommended_and_faction_scores(
    gamedata: GameData, mods: list[str]
) -> None:
    data = _weak(gamedata) if mods is BLAST else gamedata
    lo = _lo(data, "Soma Prime", mods)
    for faction in (None, "Grineer"):
        objective = combat_objective(data, faction)
        assert objective(lo) > combat_objective(_one(data), faction)(lo)


def test_area_status_crowd_keeps_each_targets_own_fight(gamedata: GameData) -> None:
    lo = _lo(gamedata, "Soma Prime", GAS)
    one = combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    many = combat_of(gamedata, lo, gamedata.enemies)
    assert [r.outcome for r in many.enemies] == [r.outcome for r in one.enemies]
    assert all(r.cost <= r.outcome.cost for r in many.enemies)
    assert any(r.cost < r.outcome.cost for r in many.enemies)


def test_area_ticks_keep_only_gas_and_electricity_dots(gamedata: GameData) -> None:
    lo = _lo(gamedata, "Soma Prime", GAS)
    one = combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    tl = AreaTicks(lo, one.conditions, None, None, gamedata.status_rules)
    events = tl.events()
    assert events
    kept = {i for e in events for i, v in enumerate(e.armored) if v}
    assert kept == {list(DamageType).index(DamageType.GAS)}
    assert not any(any(e.unarmored) for e in events)


def test_radial_aoe_parts_raise_the_crowd_score(gamedata: GameData) -> None:
    lo = _lo(gamedata, "Atomos", ["Hornet Strike"], form="incarnon")
    area = aoe_parts(lo)
    assert area is not None
    assert combat_objective(gamedata)(lo) > combat_objective(_one(gamedata))(lo)


def test_single_target_and_max_stay_one_target(gamedata: GameData) -> None:
    lo = _lo(gamedata, "Soma Prime", GAS)
    single = single_target(gamedata)
    assert single.single_target
    one = combat(lo, single.enemies, single.factions, single.status_rules)
    assert combat_objective(single)(lo) == 1 / one.score
    assert max_objective(gamedata)(lo) == max_objective(_one(gamedata))(lo)


def test_a_split_shots_aoe_part_reaches_the_crowd(gamedata: GameData) -> None:
    """Torid's normal shot: the grenade's Poison Cloud is its own AoE part (falloff end 3 m)
    and raises the crowd score; DE's summary as one part has none."""
    lo = _lo(gamedata, "Torid", PLAIN, form="normal")
    area = aoe_parts(lo)
    assert area is not None
    assert [a.name for _, a in area.parts if a] == ["Poison Cloud"]
    whole = lo.weapon.model_copy(update={"shot_parts": []})
    summary = loadout(whole, _mods(gamedata, whole, PLAIN), form="normal")
    assert aoe_parts(summary) is None
    assert combat_objective(gamedata)(lo) > combat_objective(gamedata)(summary)
    assert combat_objective(gamedata)(lo) > combat_objective(_one(gamedata))(lo)

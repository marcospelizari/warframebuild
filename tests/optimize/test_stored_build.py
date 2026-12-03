"""A search result as stored (G18): every field taken from the result, costs and `without`."""

import pytest

from app.gamedata.models import Arcane, Mod, Perk, Weapon
from app.gamedata.store import GameData
from app.optimize.scoring.driver import enemies_for
from app.optimize.scoring.forma import forma_layout, stored_forma
from app.optimize.scoring.objectives import combat_objective, max_objective
from app.optimize.scoring.searches import build_loadout, choices
from app.optimize.search import Option, Result, rounded
from app.optimize.stored_build import stored_build


def _soma(data: GameData) -> Weapon:
    return next(w for w in data.weapons if w.name == "Soma Prime")


def _result(data: GameData, weapon: Weapon) -> Result:
    by_name = {m.name: m for m in data.mods.mods}
    mods: list[Mod] = [by_name[n] for n in ("Serration", "Split Chamber", "Point Strike")]
    slots = choices(data, weapon)
    arcane = next(a for a in slots[0] if isinstance(a, Arcane))
    perks = [next(p for p in tier if isinstance(p, Perk)) for tier in slots[1:]]
    picks: tuple[Option, ...] = (arcane, *perks)
    return Result(mods, by_name["Vile Precision"], picks, 1.234567890123, "best_found", 77, True)


def test_every_field_comes_from_the_result(gamedata: GameData) -> None:
    weapon = _soma(gamedata)
    r = _result(gamedata, weapon)
    b = stored_build(gamedata, weapon, r, None, None, ["scope line"])
    assert b.mods == [m.unique_name for m in r.mods]
    assert r.exilus is not None and b.exilus == r.exilus.unique_name
    arcane, *perks = r.picks
    assert isinstance(arcane, Arcane) and b.arcane == arcane.unique_name
    assert b.perks == [p.name for p in perks if isinstance(p, Perk)] and b.perks
    assert b.score == rounded(r.score) != r.score
    assert (b.status, b.evaluations, b.budget_capped) == ("best_found", 77, True)
    assert b.search_scope == ["scope line"]
    assert b.forma == stored_forma(forma_layout(weapon, r.mods, r.exilus))
    assert stored_build(gamedata, weapon, r, None, None, [], "what_if").status == "what_if"


def test_an_empty_choice_slot_stores_no_arcane_and_no_perks(gamedata: GameData) -> None:
    weapon = _soma(gamedata)
    r = Result(_result(gamedata, weapon).mods, None, (None, None), 1.0, "optimal", 1)
    b = stored_build(gamedata, weapon, r, None, None, [])
    assert (b.exilus, b.arcane, b.perks) == (None, None, [])


def test_max_stores_no_costs_and_combat_one_per_scored_enemy(gamedata: GameData) -> None:
    weapon = _soma(gamedata)
    r = _result(gamedata, weapon)
    assert stored_build(gamedata, weapon, r, None, None, []).costs == {}
    enemies = enemies_for(gamedata, "Grineer")
    costs = stored_build(gamedata, weapon, r, None, enemies, []).costs
    assert set(costs) == {e.unique_name for e in enemies}
    assert all(c > 0 for c in costs.values())


@pytest.mark.parametrize("combat", [False, True])
def test_without_rescores_with_each_mod_the_exilus_and_the_arcane_removed(
    gamedata: GameData, combat: bool
) -> None:
    """F8, by the build's own objective: Max's or the combat score over its enemies."""
    weapon = _soma(gamedata)
    r = _result(gamedata, weapon)
    enemies = enemies_for(gamedata, "Grineer") if combat else None
    objective = combat_objective(gamedata, "Grineer") if combat else max_objective(gamedata)
    without = stored_build(gamedata, weapon, r, None, enemies, []).without
    assert r.exilus is not None and isinstance(r.picks[0], Arcane)
    assert set(without) == {
        *(m.unique_name for m in r.mods),
        r.exilus.unique_name,
        r.picks[0].unique_name,
    }

    def score(mods: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]) -> float:
        return rounded(objective(build_loadout(gamedata, weapon, mods, exilus, picks)))

    assert without[r.mods[0].unique_name] == score(r.mods[1:], r.exilus, r.picks)
    assert without[r.exilus.unique_name] == score(r.mods, None, r.picks)
    assert without[r.picks[0].unique_name] == score(r.mods, r.exilus, (None, *r.picks[1:]))

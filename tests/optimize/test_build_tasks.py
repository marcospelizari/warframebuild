"""One task of a gun's build plan: what each kind returns and stores."""

from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.build_tasks import Search, SearchKind, Swap, WhatIf, run
from app.optimize.scoring.objectives import combat_objective
from app.optimize.scoring.variants import elements, what_if
from app.optimize.search import rounded


def _gun(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _kuva(data: GameData) -> Weapon:
    """A gun with at least two bonus elements to roll."""
    return next(w for w in data.weapons if len(elements(w)) >= 2)


def test_a_search_stores_its_result_with_the_element_scope(gamedata: GameData) -> None:
    gun = _kuva(gamedata)
    first = elements(gun)[0]
    found = run(gamedata, gun, Search(SearchKind.MAX, first), budget=20)
    assert found.result is not None and found.build is not None
    assert found.build.score == rounded(found.result.score)
    rolls = len(elements(gun))
    assert found.build.search_scope == [f"elements: top {min(2, rolls)} of {rolls}"]
    assert found.build.costs == {}  # Max: no enemies


def test_a_gun_without_bonus_elements_has_no_scope_line(gamedata: GameData) -> None:
    found = run(
        gamedata, _gun(gamedata, "Soma Prime"), Search(SearchKind.COMBAT, None, "Grineer"), 20
    )
    assert found.build is not None and found.build.search_scope == []
    assert found.build.costs  # combat: one per scored enemy


def test_what_if_is_the_rounded_score_with_the_other_element(gamedata: GameData) -> None:
    gun = _kuva(gamedata)
    a, b = elements(gun)[:2]
    base = run(gamedata, gun, Search(SearchKind.COMBAT, a), budget=20).result
    assert base is not None
    found = run(gamedata, gun, WhatIf(base, b), budget=20)
    expected = what_if(gamedata, gun, base, b, combat_objective(gamedata))
    assert (found.result, found.build, found.value) == (None, None, rounded(expected))


def test_a_swap_stores_the_base_build_as_a_what_if(gamedata: GameData) -> None:
    """G15: element 1's faction build with element 2 swapped in, re-scored, not searched."""
    gun = _kuva(gamedata)
    a, b = elements(gun)[:2]
    base = run(gamedata, gun, Search(SearchKind.COMBAT, a, "Grineer"), budget=20).result
    assert base is not None
    swapped = run(gamedata, gun, Swap(base, a, b, "Grineer"), budget=20).build
    assert swapped is not None
    assert swapped.mods == [m.unique_name for m in base.mods]
    assert (swapped.status, swapped.evaluations) == ("what_if", 0)
    assert swapped.search_scope == [f"what-if: {a.value} build, not optimized for {b.value}"]
    score = what_if(gamedata, gun, base, b, combat_objective(gamedata, "Grineer"))
    assert swapped.score == rounded(score)

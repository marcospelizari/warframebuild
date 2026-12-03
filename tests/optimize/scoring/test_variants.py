import pytest

from app.domain.damage.damage_type import DamageType
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.scoring.objectives import combat_objective
from app.optimize.scoring.searches import best_combat
from app.optimize.scoring.variants import ElementResult, elements, ranked, what_if
from app.optimize.search import Result, rounded


def _weapon(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _rank(data: GameData, weapon: Weapon) -> list[ElementResult]:
    """One Recommended search per element, ranked (plan's first round, small budget)."""
    found = [
        ElementResult(e, best_combat(data, weapon, bonus=e, budget=20)) for e in elements(weapon)
    ]
    return ranked(weapon, found)


def test_kuva_gun_offers_the_six_elements(gamedata: GameData) -> None:
    hind = _weapon(gamedata, "Kuva Hind")
    found = elements(hind)
    assert DamageType.IMPACT not in found  # excluded for now (checklist)
    assert len(found) == 6
    assert elements(_weapon(gamedata, "Soma Prime")) == []


def test_elements_rank_by_their_recommended_search(gamedata: GameData) -> None:
    order = _rank(gamedata, _weapon(gamedata, "Kuva Hind"))
    scores = [rounded(r.recommended.score) for r in order]
    assert scores == sorted(scores, reverse=True)
    assert {r.element for r in order} == set(elements(_weapon(gamedata, "Kuva Hind")))


def test_what_if_keeps_the_mods_and_swaps_the_element(gamedata: GameData) -> None:
    hind = _weapon(gamedata, "Kuva Hind")
    best = _rank(gamedata, hind)[0]
    objective = combat_objective(gamedata)
    same = what_if(gamedata, hind, best.recommended, best.element, objective)
    assert same == pytest.approx(best.recommended.score)


def test_an_exact_tie_keeps_the_previous_element_1(gamedata: GameData) -> None:
    """G141: Heat and Cold tie when the build holds both mods (Coda Bassocyst 9.900, Tenet
    Plinx 2.508); without `keep` the listed order decides, with it the previous element 1."""
    hind = _weapon(gamedata, "Kuva Hind")
    a, b, c = elements(hind)[:3]

    def at(e: DamageType, score: float) -> ElementResult:
        return ElementResult(e, Result([], None, (), score, "optimal", 0))

    tie = [at(a, 9.9), at(b, 9.9), at(c, 1.0)]
    assert [r.element for r in ranked(hind, tie)] == [a, b, c]
    assert [r.element for r in ranked(hind, tie, keep=b)] == [b, a, c]
    assert [r.element for r in ranked(hind, tie, keep=c)] == [a, b, c]  # a lower score stays
    near = [at(a, 9.9), at(b, 9.9 - 1e-6)]
    assert [r.element for r in ranked(hind, near, keep=b)] == [a, b]  # exact ties only

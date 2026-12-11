"""Build objectives: what each returns for one loadout."""

import pytest

from app.gamedata.store import GameData
from app.optimize.fight.loadout import Loadout
from app.optimize.scoring.driver import enemies_for
from app.optimize.scoring.objectives import (
    combat_objective,
    combat_of,
    combat_ranked,
    enemies_objective,
    untied,
)
from app.optimize.scoring.searches import build_loadout


def _soma(data: GameData) -> Loadout:
    weapon = next(w for w in data.weapons if w.name == "Soma Prime")
    serration = next(m for m in data.mods.mods if m.name == "Serration")
    return build_loadout(data, weapon, [serration], None, ())


def test_untied_objectives_leave_ties_to_the_mod_names() -> None:
    assert untied(lambda lo: 2.5)(None) == (2.5, 0.0)  # type: ignore[arg-type]


def test_the_combat_objective_is_one_over_the_combat_cost(gamedata: GameData) -> None:
    lo = _soma(gamedata)
    enemies = enemies_for(gamedata, "Grineer")
    cost = combat_of(gamedata, lo, enemies)
    assert combat_objective(gamedata, "Grineer")(lo) == pytest.approx(1 / cost.score)
    assert enemies_objective(gamedata, enemies)(lo) == combat_objective(gamedata, "Grineer")(lo)
    value, tie = combat_ranked(gamedata, "Grineer")(lo)
    assert value == combat_objective(gamedata, "Grineer")(lo) and tie == cost.overkill


def test_recommended_fights_every_faction(gamedata: GameData) -> None:
    lo = _soma(gamedata)
    every = combat_of(gamedata, lo, list(gamedata.enemies))
    assert combat_objective(gamedata)(lo) == pytest.approx(1 / every.score)


def test_a_faction_without_enemies_is_an_error(gamedata: GameData) -> None:
    with pytest.raises(ValueError, match="no representative enemies"):
        combat_objective(gamedata, "Nobody")

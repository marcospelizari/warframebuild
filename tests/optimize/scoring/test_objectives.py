"""Build objectives: what each returns for one loadout."""

import pytest

from app.gamedata.enemies import Enemy
from app.gamedata.store import GameData
from app.optimize.fight.combat import Combat
from app.optimize.fight.crowd import crowd_combat
from app.optimize.fight.kill_stacks import CLUMP, clumped
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.fight.timeline.cycle import form_share, never_transmuting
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


def test_a_gauge_gun_keeps_the_cheaper_of_its_cycle_and_its_normal_form(
    gamedata: GameData,
) -> None:
    """Transmuting is the player's choice (G166): a gauge gun's combat is its Incarnon cycle
    or its normal form alone, aimed as its gauge-filling shots, whichever costs less."""
    weapon = gamedata.weapon_by_slug["strun-prime"]
    lo = loadout(weapon, [], incarnon=gamedata.incarnon_by_id[weapon.unique_name])
    gunners = [e for e in gamedata.enemies if e.name == "Heavy Gunner"]
    normal = never_transmuting(lo)
    assert form_share(lo) is not None and form_share(normal) is None
    assert normal.mark is not None  # a weak-point gauge: the fill shots hit heads

    def fight(x: Loadout, fought: list[Enemy]) -> Combat:
        return crowd_combat(x, fought, gamedata.factions, gamedata.status_rules)

    cycled, alone = clumped(lo, gunners, fight), clumped(normal, gunners, fight)
    assert cycled.score != pytest.approx(alone.score)
    assert combat_of(gamedata, lo, gunners).score == pytest.approx(min(cycled.score, alone.score))


def test_a_gauge_gun_transmutes_per_faction(gamedata: GameData) -> None:
    """A faction's cost over every faction is its cost alone: each faction keeps its own
    cheaper side (G166); the kept clumps make the kill times."""
    weapon = gamedata.weapon_by_slug["soma-prime"]
    lo = loadout(weapon, [], incarnon=gamedata.incarnon_by_id[weapon.unique_name])
    every = combat_of(gamedata, lo, list(gamedata.enemies))
    assert every.aimed and every.aimed != set(every.factions)  # both sides kept
    for faction, cost in every.factions.items():
        alone = combat_of(gamedata, lo, enemies_for(gamedata, faction))
        assert cost == pytest.approx(alone.score)
        assert (faction in every.aimed) == (faction in alone.aimed)
    assert every.kill_times is not None
    assert every.kill_times.window_s == pytest.approx(CLUMP * sum(r.cost for r in every.enemies))

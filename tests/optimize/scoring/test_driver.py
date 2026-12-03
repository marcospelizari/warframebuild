from collections.abc import Generator

import pytest

from app.gamedata.models import Perk
from app.gamedata.store import GameData
from app.optimize.scoring.driver import (
    cost_ranked,
    drive,
    enemies_for,
    split_picks,
    tier_options,
)


def test_drive_answers_each_batch_in_order() -> None:
    def plan() -> Generator[list[int], list[str], str]:
        first = yield [1, 2]
        second = yield [3]
        return "".join(first + second)

    asked: list[int] = []

    def answer(task: int) -> str:
        asked.append(task)
        return str(task * 10)

    assert drive(plan(), answer) == "102030"
    assert asked == [1, 2, 3]


def test_enemies_for_a_faction_without_enemies_fails(gamedata: GameData) -> None:
    assert enemies_for(gamedata, None) == list(gamedata.enemies)
    with pytest.raises(ValueError, match="no representative enemies"):
        enemies_for(gamedata, "Nobody")


def test_cost_ranked_is_one_over_the_cost_then_the_tie() -> None:
    class Fight:
        score = 4.0
        overkill = 7.0

    ranked = cost_ranked(lambda lo: Fight(), lambda c: c.overkill)
    assert ranked(None) == (0.25, 7.0)


def _perks(gamedata: GameData) -> list[Perk]:
    return next(i.perks for i in gamedata.incarnon if len({p.tier for p in i.perks}) > 1)


def test_picks_split_into_the_arcane_and_the_perks(gamedata: GameData) -> None:
    arcane, perks = gamedata.arcanes[0], _perks(gamedata)[:1]
    assert split_picks([arcane, *perks]) == (arcane, perks)
    assert split_picks([None, None, *perks]) == (None, perks)
    assert split_picks([]) == (None, [])


def test_one_slot_per_tier_none_first(gamedata: GameData) -> None:
    perks = _perks(gamedata)
    slots = tier_options(perks, lambda p: True)
    assert len(slots) == len({p.tier for p in perks})
    assert all(
        s[0] is None and len({p.tier for p in s[1:] if isinstance(p, Perk)}) == 1 for s in slots
    )
    assert tier_options(perks, lambda p: False) == [[None]] * len(slots)

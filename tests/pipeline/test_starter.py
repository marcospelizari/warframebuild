from app.gamedata.store import GameData
from app.pipeline.build.starter import STARTER, starter


def test_mk1_starter_weapons_are_left_out_with_the_reason(gamedata: GameData) -> None:
    """G171: MK1 guns and melee are listed as excluded, never built."""
    assert starter("MK1-Braton") and starter("Mk1-Bo") and not starter("Braton")
    assert not any(starter(w.name) for w in [*gamedata.weapons, *gamedata.melee])
    excluded = [*gamedata.meta.excluded_weapons, *gamedata.meta.excluded_melee]
    left = {e.name for e in excluded if e.reason == STARTER}
    assert {"MK1-Braton", "MK1-Strun", "MK1-Bo"} <= left

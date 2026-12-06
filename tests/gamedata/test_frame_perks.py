from dataclasses import replace

from app.domain.mods.effects import Stat, Support
from app.gamedata.frame_perks import conditions, without_frame
from app.gamedata.incarnon import Incarnon
from app.gamedata.models import Perk
from app.gamedata.store import GameData

LINE = "With Overshields: Increase Base Damage by +74."


def _paris(data: GameData) -> tuple[Incarnon, Perk]:
    incarnon = next(i for i in data.incarnon if i.name == "Paris Prime")
    return incarnon, next(p for p in incarnon.perks if p.name == "Guardian's Might")


def _shown(data: GameData, uid: str) -> Perk:
    return next(p for p in data.incarnon_by_id[uid].perks if p.name == "Guardian's Might")


def test_default_data_drops_frame_effects_and_lists_their_lines(gamedata: GameData) -> None:
    """G118: outside the frame build the Overshields line is not counted, as before G115c."""
    incarnon, stored = _paris(gamedata)
    assert stored.effects.support == Support.FULL
    shown = _shown(gamedata, incarnon.unique_name)
    assert [(e.stat, e.value) for e in shown.effects.effects] == [(Stat.DAMAGE, 20.0)]
    assert shown.effects.support == Support.PARTIAL
    assert shown.effects.unparsed == [LINE]


def test_frame_data_keeps_frame_effects(gamedata: GameData) -> None:
    incarnon, stored = _paris(gamedata)
    framed = replace(gamedata, frame=True)
    assert _shown(framed, incarnon.unique_name) == stored
    assert conditions(incarnon.perks) == ["Sprint Speed 1.2 or Higher", "Overshields"]


def test_incarnon_without_frame_effects_is_kept_as_is(gamedata: GameData) -> None:
    soma = next(i for i in gamedata.incarnon if i.name == "Soma Prime")
    assert conditions(soma.perks) == []
    assert without_frame(soma) is soma

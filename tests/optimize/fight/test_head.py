"""How each shot part lands on a head (R5, Enemy_Body_Parts)."""

from app.domain.weapons.kinds import ShotType
from app.gamedata.models import Attack, Headshot, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.head import FLAT_HEAD, HeadArgs, head_args

MARK = Headshot(form="normal", reason="test", source=None)


def _attack(data: GameData) -> Attack:
    weapon: Weapon = next(w for w in data.weapons if w.attacks)
    return weapon.attacks[0]


def test_area_parts_never_headshot(gamedata: GameData) -> None:
    aoe = _attack(gamedata).model_copy(update={"shot_type": ShotType.AOE})
    assert head_args(aoe, MARK) is None


def test_a_plain_part_gets_the_mark_s_rules(gamedata: GameData) -> None:
    plain = _attack(gamedata).model_copy(update={"shot_type": None, "extra_headshot": None})
    assert head_args(plain, MARK) == HeadArgs(False, 0.0, 0.0)
    assert head_args(None, MARK) == HeadArgs(False, 0.0, 0.0)  # summary stats
    flat = MARK.model_copy(update={"flat": True})
    assert head_args(plain, flat) == HeadArgs(True, 0.0, 0.0)


def test_extra_headshot_damage_joins_the_bonuses_unless_marked_separate(
    gamedata: GameData,
) -> None:
    extra = _attack(gamedata).model_copy(update={"shot_type": None, "extra_headshot": 0.5})
    assert head_args(extra, MARK) == HeadArgs(False, 0.5, 0.0)
    separate = MARK.model_copy(update={"separate_extra": True})
    assert head_args(extra, separate) == HeadArgs(False, 0.0, 0.5)


def test_the_flat_head_value_puts_heads_at_one_x(gamedata: GameData) -> None:
    flat = _attack(gamedata).model_copy(update={"shot_type": None, "extra_headshot": FLAT_HEAD})
    assert head_args(flat, MARK) == HeadArgs(True, 0.0, 0.0)

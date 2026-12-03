from app.domain.damage.damage_type import DamageType
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.pipeline.build import shot_parts


def _gun(data: GameData, name: str) -> Weapon:
    w = next(w for w in data.weapons if w.name == name)
    return w.model_copy(update={"shot_parts": []})


def test_children_that_sum_to_des_summary_split_the_shot(gamedata: GameData) -> None:
    """Ogris: 100 Blast impact + 600 Blast explosion = DE's 700. Kuva Ogris: DE's float32
    summary (Blast 348.99997) still matches. Soma Prime has no children."""
    guns = [_gun(gamedata, n) for n in ("Ogris", "Kuva Ogris", "Soma Prime")]
    out, left = shot_parts.apply(guns, gamedata.incarnon)
    assert [w.shot_parts for w in out] == [
        ["Rocket Impact", "Rocket Explosion"],
        ["Rocket Impact", "Rocket Explosion"],
        [],
    ]
    assert left == []


def test_incarnon_form_attacks_are_never_shot_parts(gamedata: GameData) -> None:
    [out], _ = shot_parts.apply([_gun(gamedata, "Prisma Angstrum")], gamedata.incarnon)
    assert out.shot_parts == ["Single Rocket Impact", "Single Rocket Explosion"]


def test_a_summary_that_is_not_the_sum_or_a_dot_child_is_left_for_review(
    gamedata: GameData,
) -> None:
    """Lenz: DE's summary leaves out Bubble Collapse; Tysis: its child is a DoT pseudo-attack."""
    guns = [_gun(gamedata, n) for n in ("Lenz", "Tysis")]
    out, left = shot_parts.apply(guns, gamedata.incarnon)
    assert [w.shot_parts for w in out] == [[], []]
    assert left == ["Lenz", "Tysis"]


def test_the_sum_is_checked_per_damage_type(gamedata: GameData) -> None:
    ogris = _gun(gamedata, "Ogris")
    moved = ogris.model_copy(update={"damage": {DamageType.BLAST: 600.0, DamageType.HEAT: 100.0}})
    [out], left = shot_parts.apply([moved], gamedata.incarnon)
    assert out.shot_parts == [] and left == ["Ogris"]

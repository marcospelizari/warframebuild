import pytest

from app.gamedata.store import GameData
from app.optimize.fight.loadout import BuildError
from app.pipeline import predict, predict_melee
from app.pipeline.refresh import Paths

BO = ["Galvanized Steel", "Blood Rush", "Primed Fury", "Primed Fever Strike"]


def test_melee_prediction(gamedata: GameData, paths: Paths) -> None:
    """Arsenal out of Incarnon form (as the arsenal screen); Start at combo x1 with no kill
    stacks is slower than Stacked at max combo; per-hit and crowd lines follow."""
    data = predict.at_level(gamedata, paths.raw, paths.reference, 220)
    bo = next(w for w in data.melee if w.name == "Bo Prime")
    assert predict_melee.is_melee(data, "Bo Prime")
    assert not predict_melee.is_melee(data, "Soma Prime")
    req = predict.Request("Bo Prime", BO, arcane="Melee Influence", enemy="Lancer")
    out = predict_melee.predict(data, req)
    assert f"range: {bo.range:.1f} m" in out.arsenal  # no form +4 m, no range mod
    assert f"attack speed: {bo.attack_speed * 1.55:.2f}" in out.arsenal  # Primed Fury
    start, stacked = out.phases
    assert start.removed <= stacked.removed
    assert [d.split(" hit:")[0] for d in out.details[:2]] == ["Start", "Stacked"]
    assert out.details[2].startswith("swing: reach")


def test_melee_takes_enemy_auras_only(gamedata: GameData) -> None:
    req = predict.Request("Bo Prime", BO, aura="No Such Aura")
    with pytest.raises(BuildError) as error:
        predict_melee.predict(gamedata, req)
    assert error.value.code == "unknown_aura"


def test_share_is_for_guns(gamedata: GameData) -> None:
    with pytest.raises(BuildError) as error:
        predict_melee.predict(gamedata, predict.Request("Bo Prime", BO, share=0.5))
    assert error.value.code == "unsupported_share"

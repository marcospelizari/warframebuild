from dataclasses import replace

import pytest

from app.gamedata.store import GameData
from app.optimize.loadout import BuildError
from app.pipeline import predict
from app.pipeline.refresh import Paths

SOMA = ["Serration", "Galvanized Chamber", "Primed Cryo Rounds", "Malignant Force"]


def test_stacked_kills_faster_than_start(gamedata: GameData, paths: Paths) -> None:
    data = predict.at_level(gamedata, paths.raw, paths.reference, 220)
    out = predict.predict(
        data, predict.Request("Soma Prime", SOMA, arcane="Primary Merciless", enemy="Lancer")
    )
    assert (out.level, out.enemy) == (220, "Lancer")
    start, stacked = out.phases
    assert start.form == "normal" and stacked.form == "incarnon"
    assert stacked.ttk is not None
    assert start.ttk is None or start.ttk > stacked.ttk
    assert "critical chance: 30.0%" in out.arsenal  # base crit, no crit mods


def test_unknown_names_fail(gamedata: GameData) -> None:
    with pytest.raises(BuildError) as error:
        predict.predict(gamedata, predict.Request("Soma Prime", ["No Such Mod"]))
    assert error.value.code == "unknown_mod"


def test_corrosive_projection_lowers_armor(gamedata: GameData, paths: Paths) -> None:
    """Corrosive Projection keeps 82% armor (Corrosive_Projection:22): 2,700 -> 2,214 armor,
    81.5% reduction instead of 90%, so the same build kills faster (2026-11-28 clips: 1.88x
    per hit). Fixture enemy: Lancer."""
    data = predict.at_level(gamedata, paths.raw, paths.reference, 220)
    req = predict.Request("Soma Prime", SOMA, arcane="Primary Merciless", enemy="Lancer")
    plain = predict.predict(data, req).phases[1]
    aura = predict.predict(data, replace(req, aura="Corrosive Projection")).phases[1]
    assert plain.ttk is not None and aura.ttk is not None
    assert aura.ttk < plain.ttk


def test_unknown_aura_fails(gamedata: GameData) -> None:
    req = predict.Request("Soma Prime", SOMA, aura="No Such Aura")
    with pytest.raises(BuildError) as error:
        predict.predict(gamedata, req)
    assert error.value.code == "unknown_aura"

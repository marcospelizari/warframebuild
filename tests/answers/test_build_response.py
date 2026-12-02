"""`build_response` rejects a choice with a plain error: code, message, field, no status."""

import pickle

import pytest

from app.answers.build_response import ChoiceError, build_response
from app.answers.schemas.build import CalcRequest
from app.gamedata.store import GameData


@pytest.mark.parametrize(
    ("body", "code", "field"),
    [
        ({"weapon": "nope"}, "unknown_weapon", "weapon"),
        ({"weapon": "soma-prime", "mods": ["/x"]}, "unknown_mod", "mods[0]"),
        ({"weapon": "soma-prime", "arcane": "/x"}, "unknown_arcane", "arcane"),
        ({"weapon": "soma-prime", "perks": ["Nope"]}, "unknown_perk", "perks[0]"),
    ],
)
def test_bad_choices_raise_a_plain_error(
    gamedata: GameData, body: dict[str, object], code: str, field: str
) -> None:
    with pytest.raises(ChoiceError) as raised:
        build_response(gamedata, CalcRequest.model_validate(body))
    assert (raised.value.code, raised.value.field) == (code, field)
    assert not hasattr(raised.value, "status")


def test_choice_error_survives_a_process_boundary() -> None:
    """Deep review 01 R10: raised on an answer worker, it is pickled back whole."""
    back = pickle.loads(pickle.dumps(ChoiceError("unknown_mod", "no such mod", "mods[0]")))
    assert (type(back), back.code, back.message, back.field, str(back)) == (
        ChoiceError,
        "unknown_mod",
        "no such mod",
        "mods[0]",
        "no such mod",
    )

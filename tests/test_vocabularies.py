"""Each API-facing vocabulary is a `Literal` (OpenAPI keeps its inline enum) with one
constant per value beside it (G151); these pin the two together."""

from typing import Any, get_args

import pytest

from app.answers.schemas import tiers
from app.domain.weapons import forms
from app.gamedata import builds, models
from app.gamedata.melee import builds as melee


def _values(alias: Any) -> set[str]:
    out: set[str] = set()
    for a in get_args(alias):
        out |= _values(a) if get_args(a) else {a}
    return out


@pytest.mark.parametrize(
    ("alias", "constants"),
    [
        (builds.Status, {builds.OPTIMAL, builds.BEST_FOUND, builds.WHAT_IF}),
        (melee.MeleeMode, {melee.NORMAL, melee.SLAM, melee.THROW}),
        (forms.PerkForm, {forms.NORMAL, forms.INCARNON, forms.BOTH}),
        (models.ChoiceKind, {models.EntryKind.PERK, models.EntryKind.MOD, models.EntryKind.ARCANE}),
        (tiers.TierBuild, {tiers.RECOMMENDED, tiers.SINGLE_TARGET}),
    ],
)
def test_each_value_has_its_constant(alias: Any, constants: set[str]) -> None:
    assert _values(alias) == constants

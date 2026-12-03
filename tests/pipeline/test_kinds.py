"""Source spellings of weapon type, shot type and trigger map to ours once; an unknown value
fails the refresh (PLAN G145, architecture_02 P1)."""

from collections.abc import Callable

import pytest

from app.domain.weapons.kinds import FireTrigger, ShotType, WeaponType
from app.pipeline.errors import RefreshError
from app.pipeline.sources import de_export, wfcd


def test_every_kind_has_a_source_spelling() -> None:
    assert set(wfcd.WEAPON_TYPES.values()) == set(WeaponType) - {WeaponType.MELEE}
    assert set(wfcd.SHOT_TYPES.values()) == set(ShotType)
    assert set(de_export.TRIGGERS.values()) == set(FireTrigger)
    assert set(wfcd.SHOT_TYPE_DIRECT) == {*ShotType, None}


def test_both_hit_scan_spellings_are_one_shot_type() -> None:
    assert wfcd.shot_type("Hitscan", "w") == wfcd.shot_type("Hit-Scan", "w") == ShotType.HIT_SCAN
    assert wfcd.shot_type(None, "w") is None


@pytest.mark.parametrize(
    ("read", "value", "error"),
    [
        (wfcd.weapon_type, "Arch-Gun", "unknown WFCD weapon type 'Arch-Gun'"),
        (wfcd.shot_type, "Beam", "unknown shot type 'Beam'"),
        (de_export.trigger, "SPOOL", "unknown DE trigger 'SPOOL'"),
        (de_export.trigger, None, "unknown DE trigger None"),
    ],
)
def test_an_unknown_value_fails_the_refresh(
    read: Callable[[object, str], object], value: object, error: str
) -> None:
    with pytest.raises(RefreshError, match=error):
        read(value, "Some Gun")

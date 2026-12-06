from pathlib import Path

import pytest

from app.domain.weapons.kinds import FireTrigger
from app.gamedata.store import GameData
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wiki.weapon_data import MODULES, SUFFIX, load

GUN = "/Lotus/Weapons/Test/Gun"


def _modules(tmp_path: Path, charges: str) -> Path:
    attack = '{ AttackName = "Incarnon Form", AmmoCost = 1' + charges + " }"
    entry = f'return {{ Gun = {{ Attacks = {{ {attack} }}, InternalName = "{GUN}" }} }}'
    (tmp_path / f"{MODULES[0]}{SUFFIX}").write_text(entry, encoding="utf-8")
    (tmp_path / f"{MODULES[1]}{SUFFIX}").write_text("return {}", encoding="utf-8")
    return tmp_path


def test_incarnon_charges_are_read_per_attack(tmp_path: Path) -> None:
    """Prisma Angstrum's Incarnon Form: IncarnonCharges = 120 (saved module)."""
    data = load(_modules(tmp_path, ", IncarnonCharges = 120"))
    assert data[GUN].attacks["Incarnon Form"].incarnon_charges == 120
    assert load(_modules(tmp_path, ""))[GUN].attacks["Incarnon Form"].incarnon_charges is None


@pytest.mark.parametrize("value", ["0", "1.5", '"x"'])
def test_invalid_incarnon_charges_fail_the_refresh(tmp_path: Path, value: str) -> None:
    with pytest.raises(RefreshError, match="IncarnonCharges"):
        load(_modules(tmp_path, f", IncarnonCharges = {value}"))


@pytest.mark.parametrize(
    ("trigger", "own"),
    [
        ("Semi-Auto", FireTrigger.SEMI),
        ("Semi", FireTrigger.SEMI),
        ("Auto", FireTrigger.AUTO),
        ("Held", FireTrigger.HELD),
        ("Auto / Semi", None),
        ("DoT", None),
    ],
)
def test_own_trigger_of_one_mode(tmp_path: Path, trigger: str, own: FireTrigger | None) -> None:
    """Phenmor's Incarnon Form is Auto on a Semi gun (saved module); several modes: the gun's."""
    data = load(_modules(tmp_path, f', Trigger = "{trigger}"'))
    assert data[GUN].attacks["Incarnon Form"].trigger is own
    assert load(_modules(tmp_path, ""))[GUN].attacks["Incarnon Form"].trigger is None


def test_an_unknown_trigger_fails_the_refresh(tmp_path: Path) -> None:
    with pytest.raises(RefreshError, match="Trigger"):
        load(_modules(tmp_path, ', Trigger = "Sideways"'))


def test_phenmor_and_laetum_forms_fire_full_auto(gamedata: GameData) -> None:
    """Committed gamedata/: Auto forms of Semi guns (saved Phenmor:56, Laetum:63); Phenmor's
    spools down (Phenmor:14)."""
    for name in ("Phenmor", "Laetum"):
        gun = next(w for w in gamedata.weapons if w.name == name)
        form = next(a for a in gun.attacks if a.name == "Incarnon Form")
        assert gun.trigger == FireTrigger.SEMI and form.trigger == FireTrigger.AUTO
        spool = form.spool_down
        if name == "Laetum":
            assert spool is None
        else:
            assert spool is not None and spool.spool() == (0.6, 51)

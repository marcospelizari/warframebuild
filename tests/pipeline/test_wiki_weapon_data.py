from pathlib import Path

import pytest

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

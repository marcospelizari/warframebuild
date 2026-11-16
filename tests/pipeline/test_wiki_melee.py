from pathlib import Path

import pytest

from app.domain.polarity import Polarity
from app.pipeline.errors import RefreshError
from app.pipeline.sources import wiki_melee

ROW = '\t["{name}"] = {{ Class = "Sword", InternalName = "/{name}", {extra} }},\n'


def _module(tmp_path: Path, *rows: str) -> Path:
    (tmp_path / f"{wiki_melee.MODULE}{wiki_melee.SUFFIX}").write_text(
        "return {\n" + "".join(rows) + "}"
    )
    return tmp_path


def test_missing_polarities_are_unknown_and_empty_ones_are_none(tmp_path: Path) -> None:
    folder = _module(
        tmp_path,
        ROW.format(name="A", extra='Polarities = { "Madurai", "Zenurik" }'),
        ROW.format(name="B", extra="Polarities = { }"),
        ROW.format(name="C", extra='Traits = { "Incarnon" }, Family = "Cee"'),
    )
    rows = wiki_melee.load(folder)
    assert rows["/A"].polarities == [Polarity.MADURAI, Polarity.ZENURIK]
    assert rows["/B"].polarities == []
    assert rows["/C"].polarities is None and rows["/C"].native_incarnon
    assert (rows["/A"].family, rows["/C"].family) == (None, "Cee")


def test_an_unknown_polarity_stops_the_refresh(tmp_path: Path) -> None:
    folder = _module(tmp_path, ROW.format(name="A", extra='Polarities = { "Penjaga" }'))
    with pytest.raises(RefreshError, match="unknown polarity"):
        wiki_melee.load(folder)

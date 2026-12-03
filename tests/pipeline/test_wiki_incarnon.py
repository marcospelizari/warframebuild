import pytest

from app.parse.incarnon import parse_perk
from app.pipeline.build.incarnon import RESETS_ON_RELOAD, reset_on_reload
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wiki import local as wiki_local
from app.pipeline.sources.wiki.incarnon import (
    NATIVE_FEED,
    _fill,
    clean,
    genesis,
    native,
    native_stems,
)
from app.pipeline.sources.wiki.local import Page
from tests.conftest import GENESIS_STUB, LAETUM_STUB, ROOT


def test_genesis_fills_values_per_variant() -> None:
    perks = {(p.weapon, p.name): p for p in genesis(GENESIS_STUB)}
    assert len(perks) == 4
    prime = perks[("Lex Prime", "Critical Parallel")]
    assert prime.tier == 4
    assert prime.lines == [
        "Increase Base Critical Chance by +19%.",
        "Increase Base Critical Damage Multiplier by +0.4x.",
    ]
    assert perks[("Lex", "Critical Parallel")].lines[0].endswith("+20%.")
    assert perks[("Lex", "Executioner's Dawn")].notes == [
        "The bonus does not apply to the Incarnon form."
    ]


def test_fill_a_value_that_carries_its_unit() -> None:
    line = "Increase Base Critical Damage Multiplier by +Yx."
    assert _fill(line, {"Y": "0.6x"}) == "Increase Base Critical Damage Multiplier by +0.6x."
    assert _fill(line, {"Y": "0.6"}) == "Increase Base Critical Damage Multiplier by +0.6x."
    assert _fill("by +X%.", {"X": "4%"}) == "by +4%."


def test_native_page_has_one_weapon() -> None:
    perks = native("Laetum", LAETUM_STUB)
    names = ["Elemental Excess", "Devouring Attrition", "Overwhelming Attrition"]
    assert [p.name for p in perks] == names
    assert perks[1].notes[0].startswith("Damage bonus is multiplicative")


def test_value_cells_must_cover_every_variant() -> None:
    broken = GENESIS_STUB.replace('| style="text-align:center" | X = 19%\n', "")
    with pytest.raises(RefreshError, match="value cell"):
        genesis(broken)


def test_clean_markup() -> None:
    assert clean("'''+20%''' [[Status Chance|status]] {{D|Heat}} [[File:x.png|64px]]") == (
        "+20% status Heat"
    )


def test_native_pages_come_from_the_saved_page_list() -> None:
    """U7: a new native Incarnon gun needs its saved page and a wiki_pages.json row, no code."""
    pages = wiki_local.pages(ROOT / "reference")
    stems = native_stems(pages)
    assert {"Laetum", "Onos", "Thalys"} <= set(stems)
    assert "Incarnon_Evolutions" not in stems  # Genesis table, read separately
    new = Page("New_Gun", "New Gun", "high", [NATIVE_FEED])
    assert "New_Gun" in native_stems([*pages, new])


def test_a_perk_whose_icon_says_reset_on_reload_loses_its_stacks() -> None:
    """Blazing Barrel's icon (saved Incarnon_Evolutions:3525) marks its on-fire stacks as lost
    on every reload; its other effects stay as parsed."""
    icon = "'''Critical Parallel''' [[File:GainMultishotOnFireResetOnReload(xWhite).png|64px]]"
    stub = GENESIS_STUB.replace("'''Critical Parallel'''", icon)
    perk = next(p for p in genesis(stub) if p.name == "Critical Parallel")
    assert perk.icon == "GainMultishotOnFireResetOnReload"
    assert RESETS_ON_RELOAD.search(perk.icon)
    parsed, _ = parse_perk(
        ["Increase Base Damage by +175.", "On Firing: +5% Multishot. Stacks up to 10x"], []
    )
    marked = reset_on_reload(parsed)
    assert [e.when.resets_on_reload for e in marked.effects] == [False, True]

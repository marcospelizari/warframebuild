from pathlib import Path

import pytest

from app.domain.weapons.kinds import FillKind
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wiki.incarnon_gauge import load, parse

# Fill lines in the shape of the saved Genesis pages (Strun_Incarnon_Genesis:14, :18;
# Sicarus_Incarnon_Genesis:16; Stug_Incarnon_Genesis:14, :19; Atomos_Incarnon_Genesis:21).
B = "'''"
STRUN = (
    "===Overview===\n"
    f"*Incarnon Form is charged by ... {B}40{B} weakpoints hits will completely fill the gauge.\n"
    "**Individual [[Multishot]] bullets can build charges.\n"
    "===Evolutions===\n"
    "*[[Multishot]] does not build charges here (another section).\n"
)
SICARUS = f"* ... {B}12{B} weakpoints (or {B}4{B} bursts) will completely fill the gauge.\n"
STUG = (
    f"* ... {B}30{B} direct hits will completely fill the gauge.\n"
    "** ...\n"
    f"*** [[Multishot]] increases blob size, so it does {B}not{B} increase the Incarnon "
    "charges gained per blob.\n"
)
ATOMOS = (
    f"* ... {B}21{B} weakpoint hits will completely fill the gauge.\n"
    "**As a [[Continuous Weapon]], [[Multishot]] ... and thus does not assist in charging.\n"
)


def test_fill_count_kind_and_line() -> None:
    g = parse("Strun_Incarnon_Genesis", STRUN)
    assert (g.hits, g.kind, g.per_pellet) == (40, FillKind.WEAKPOINT, True)
    assert g.source == "Strun_Incarnon_Genesis:2"  # another section's Multishot line is not read


def test_the_burst_count_restates_the_hits() -> None:
    g = parse("Sicarus_Incarnon_Genesis", SICARUS)
    assert (g.hits, g.kind) == (12, FillKind.WEAKPOINT)


@pytest.mark.parametrize(
    ("text", "kind", "source"),
    [(STUG, FillKind.DIRECT, "Stug:1, :3"), (ATOMOS, FillKind.WEAKPOINT, "Stug:1, :2")],
)
def test_multishot_that_builds_no_charge(text: str, kind: FillKind, source: str) -> None:
    g = parse("Stug", text)
    assert (g.kind, g.per_pellet, g.source) == (kind, False, source)


@pytest.mark.parametrize(
    "text", [f"* {B}5{B} headshots will completely fill the gauge.", "* no fill count here"]
)
def test_unknown_wording_or_no_fill_line_fails(text: str) -> None:
    with pytest.raises(RefreshError):
        parse("X_Incarnon_Genesis", text)


def test_load_reads_genesis_and_native_pages(tmp_path: Path) -> None:
    (tmp_path / "Ack_&_Brunt_Incarnon_Genesis.wikitext").write_text(STRUN)
    (tmp_path / "Laetum.wikitext").write_text(ATOMOS)
    got = load(tmp_path, {"Ack & Brunt", "Laetum", "Soma"}, ["Laetum"])
    assert sorted(got) == ["Ack & Brunt", "Laetum"]  # Soma: no saved page, left out
    assert got["Laetum"].source.startswith("Laetum:")

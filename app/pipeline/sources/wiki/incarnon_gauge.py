"""Incarnon Transmutation gauge fill counts from saved wiki pages (T2): a Genesis block's
`<Block>_Incarnon_Genesis` page when saved (no wiki_pages.json row needed), a native Incarnon
gun's own page. Wiki-derived: CC BY-NC-SA 3.0.

Fill line: "'''40''' weakpoints hits will completely fill the gauge" (Strun_Incarnon_Genesis:14),
"'''30''' direct hits will ..." (Stug_Incarnon_Genesis:14). Sicarus and Sybaris add the count
per burst, "(or '''4''' bursts)" (Sicarus_Incarnon_Genesis:16): left out, one shot here is one
bullet of a burst. Multishot pellets are hits unless the page says they are not
(Stug_Incarnon_Genesis:19, Atomos_Incarnon_Genesis:21).
"""

import re
from dataclasses import dataclass
from pathlib import Path

from app.domain.weapons.kinds import FillKind
from app.pipeline.errors import RefreshError

GENESIS_SUFFIX = "_Incarnon_Genesis"
# The page's words for the hits that fill the gauge; another wording fails the refresh.
KINDS = {
    "weakpoints hits": FillKind.WEAKPOINT,
    "weakpoint hits": FillKind.WEAKPOINT,
    "weakpoints": FillKind.WEAKPOINT,
    "direct hits": FillKind.DIRECT,
}

_FILL = re.compile(
    r"'''(\d+)'''\s+([^'(]+?)\s+(?:\(or\s+'''\d+'''\s+bursts\)\s+)?will completely fill the gauge"
)
_NO_MULTISHOT = re.compile(r"\[\[Multishot\]\].*\bnot\b.*charg", re.I)
_HEADING = re.compile(r"^==")  # the next heading ends the fill line's section


@dataclass(frozen=True)
class RawGauge:
    hits: int
    kind: FillKind
    per_pellet: bool  # False: the page says Multishot builds no extra charge
    source: str  # page:line of the fill line, then of the no-Multishot line


def load(wiki_dir: Path, blocks: set[str], native_stems: list[str]) -> dict[str, RawGauge]:
    """Block name ("Ack & Brunt", or a native gun's name) -> its gauge. A block with no saved
    page is left out (refresh lists its guns); a saved page with no fill line fails."""
    native = {s.replace("_", " ") for s in native_stems}
    out: dict[str, RawGauge] = {}
    for block in sorted(blocks):
        stem = block.replace(" ", "_") + ("" if block in native else GENESIS_SUFFIX)
        path = wiki_dir / f"{stem}.wikitext"
        if path.is_file():
            out[block] = parse(stem, path.read_text(encoding="utf-8"))
    return out


def parse(stem: str, text: str) -> RawGauge:
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if "will completely fill the gauge" not in line:
            continue
        m = _FILL.search(line)
        kind = KINDS.get(m.group(2)) if m else None
        if m is None or kind is None:
            raise RefreshError(f"{stem}:{i + 1}: unknown gauge fill wording")
        source = f"{stem}:{i + 1}"
        none = _no_multishot(lines, i)
        if none is not None:
            source += f", :{none + 1}"
        return RawGauge(int(m.group(1)), kind, none is None, source)
    raise RefreshError(f"{stem}: no Incarnon gauge fill line")


def _no_multishot(lines: list[str], start: int) -> int | None:
    """Index of the line in the fill line's section saying Multishot gives no charge."""
    for i in range(start + 1, len(lines)):
        if _HEADING.match(lines[i]):
            return None
        if _NO_MULTISHOT.search(lines[i]):
            return i
    return None

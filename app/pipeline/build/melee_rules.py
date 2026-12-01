"""reference/melee_rules.json -> melee rules (PLAN G96, G97): arcane, combo, heavy slam and
glaive throw rows cite their saved wiki lines; the slam cycle is a stated decision."""

from typing import Any

from pydantic import ValidationError

from app.gamedata.melee_rules import (
    ComboRules,
    GlaiveThrowRules,
    HeavySlamRules,
    MeleeArcaneRules,
    MeleeRules,
)
from app.pipeline.build.inputs import require_cites, require_verified
from app.pipeline.errors import RefreshError

FILE = "melee_rules.json"
_KEYS = {"about", "arcanes", "combo", "heavy_slam", "slam_cycle", "glaive_throw"}
_NOT_RULE = {"source", "verified", "decision"}


def build(table: dict[str, Any], titles: dict[str, str]) -> MeleeRules:
    """`titles`: saved wiki stem -> title (reference/wiki_pages.json)."""
    if set(table) != _KEYS:
        raise RefreshError(f"reference/{FILE}: keys must be {sorted(_KEYS)}")
    for key in ("arcanes", "combo", "heavy_slam", "glaive_throw"):
        require_verified(table[key], FILE, key)
        require_cites(table[key].get("source"), FILE, key, titles)
    cycle = table["slam_cycle"]
    require_verified(cycle, FILE, "slam_cycle")
    if not isinstance(cycle.get("decision"), str) or not cycle["decision"].strip():
        raise RefreshError(f"reference/{FILE} slam_cycle: `decision` states who chose it, when")
    try:
        return MeleeRules(
            arcanes=MeleeArcaneRules(**_rule(table["arcanes"])),
            combo=ComboRules(**_rule(table["combo"])),
            heavy_slam=HeavySlamRules(**_rule(table["heavy_slam"]), **_rule(cycle)),
            glaive_throw=GlaiveThrowRules(**_rule(table["glaive_throw"])),
        )
    except (ValidationError, TypeError) as error:
        raise RefreshError(f"reference/{FILE}: {error}") from error


def _rule(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in _NOT_RULE}

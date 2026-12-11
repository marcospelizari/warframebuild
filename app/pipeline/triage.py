"""Which weapons build-all copies, gates or searches, and why (PLAN G90 U3, G108).

A weapon whose input key matches the current release's is copied. One whose key differs
only through calculator code (its key under the release's calculator version matches) goes
through the result gate, unless the search package or the budget changed. Any other is
searched, with the reason.
"""

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from app.gamedata.release import AnswerKind

NEW = "new"
SEARCH_CHANGED = "search code changed"
GAME_DATA = "game data changed"  # `changed_reason` when only the game data changed
TARGETED = "game data changed in mods or arcanes only"  # searched from the stored builds (G170)


@dataclass(frozen=True)
class Triage:
    copied: set[str] = field(default_factory=set)
    gated: set[str] = field(default_factory=set)
    searched: dict[str, str] = field(default_factory=dict)  # slug -> reason
    improved: set[str] = field(default_factory=set)  # unchanged, capped builds searched on (G120)
    reseeded: set[str] = field(default_factory=set)  # guns searched again from their builds
    targeted: dict[str, frozenset[str]] = field(default_factory=dict)  # slug -> changed items


def manifest(previous: Path | None) -> dict[str, object]:
    if previous is None:
        return {}
    try:
        found = json.loads((previous / "manifest.json").read_bytes())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def triage(
    previous: Path | None,
    keys: dict[str, str],
    before: dict[str, str] | None,
    inputs: str,
    folder: str,
    same_search: bool,
    changed: str,
) -> Triage:
    """`before`: the keys under the current release's calculator version (None: it has
    none for this class); `changed`: the reason given when a weapon's data changed."""
    stored: dict[str, str] = {}
    if previous is not None:
        try:
            stored = json.loads((previous / inputs).read_bytes())
        except (OSError, ValueError):
            stored = {}  # release made before U3 (or before melee builds)
    out = Triage()
    for slug, key in sorted(keys.items()):
        if slug not in stored or not (previous and (previous / folder / f"{slug}.json").is_file()):
            out.searched[slug] = NEW
        elif stored[slug] == key:
            out.copied.add(slug)
        elif not same_search:
            out.searched[slug] = SEARCH_CHANGED
        elif before is not None and before.get(slug) == stored[slug]:
            out.gated.add(slug)
        else:
            out.searched[slug] = changed
    return out


def changed_reason(old: dict[str, object], dataset: str, reference: str, budget: int) -> str:
    if old.get("budget") != budget:
        return "budget changed"
    parts = [
        name
        for name, now, field_ in (
            ("game data", dataset, "dataset_hash"),
            ("reference", reference, "reference_hash"),
        )
        if old.get(field_) != now
    ]
    return f"{' and '.join(parts)} changed" if parts else "inputs changed"


def start_line(guns: Triage, melee: Triage, capped: int, recorded: bool) -> str:
    """The reasons part of build-all's first line."""
    classes = [n for n, t in ((AnswerKind.GUNS, guns), (AnswerKind.MELEE, melee)) if t.gated]
    gated = len(guns.gated) + len(melee.gated)
    parts = [f"calculator code changed ({' and '.join(classes)}): {gated} gated"] if gated else []
    reasons = Counter([*guns.searched.values(), *melee.searched.values()])
    parts += [f"{r}: {n}" for r, n in sorted(reasons.items())]
    if improved := len(guns.improved) + len(melee.improved):
        parts.append(f"improve (weapons with capped builds, searched on): {improved}")
    if guns.reseeded:
        parts.append(f"reseed (guns searched again from their builds): {len(guns.reseeded)}")
    parts.append(f"copied: {len(guns.copied) + len(melee.copied)}")
    note = "" if recorded else " (not recorded before G108)"
    parts.append(f"stored builds that ended at the budget: {capped}{note}")
    return "; ".join(parts)

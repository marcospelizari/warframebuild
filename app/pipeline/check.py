"""Change detection after a game update (G41/G48).

Sources are compared with what the current gamedata/ was built from (meta.json), so a
failed refresh never hides a change. `wfb check` (before a refresh) lists changed
sources, reference rows verified before the last data change, and the wiki pages.
`wfb refresh` adds, after building, new/changed/removed entries and the rows they touch.
"""

from collections.abc import Sequence
from pathlib import Path

from app.domain.mods.effects import Support
from app.gamedata.incarnon import Incarnon
from app.gamedata.meta import SourceRecord
from app.pipeline.build import Dataset
from app.pipeline.changes import EntryDiff
from app.pipeline.reference_rows import RefRow
from app.pipeline.sources import Fetched, export_plus, saved_date, sha256_16, wfcd
from app.pipeline.sources import de_export as de
from app.pipeline.sources.http import PoliteClient
from app.pipeline.sources.wiki.incarnon import NATIVE_FEED
from app.pipeline.sources.wiki.local import pages

MAX_LISTED = 25


# ---------- sources ----------


def changed(
    fetched: list[Fetched],
    built_from: list[SourceRecord] | None,
    no_dataset: str = "no current dataset",
) -> list[str]:
    """Sources that differ from the ones the current dataset was built from.

    `no_dataset` is the line when there is nothing to compare with (unreadable or none).
    """
    if built_from is None:
        return [no_dataset]
    known = {s.path: s for s in built_from}
    out = []
    for f in fetched:
        if f.path == de.INDEX_PATH:
            continue  # changes whenever any export changes; the exports are listed instead
        rec = known.get(f.path)
        if (
            rec is None
            or rec.url != f.url
            or (f.data is not None and rec.sha256_16 != sha256_16(f.data))
        ):
            out.append(f.path)
    return out


def source_changes(client: PoliteClient, built_from: list[SourceRecord] | None) -> list[str]:
    """For `wfb check`: DE index only (export URLs carry their hash), WFCD into memory."""
    _, exports = de.resolve(client)
    return changed(exports + wfcd.fetch(client), built_from)


# ---------- report text ----------


def _names(names: list[str]) -> str:
    shown = ", ".join(names[:MAX_LISTED])
    return shown + (f" … (+{len(names) - MAX_LISTED})" if len(names) > MAX_LISTED else "")


def support_lines(dataset: Dataset) -> list[str]:
    """R6: entries the calculator does not fully model; builds leave them out."""
    out = []
    for kind, entries in (("mods", dataset.mods), ("arcanes", dataset.arcanes)):
        for level in (Support.UNSUPPORTED, Support.PARTIAL):
            names = sorted(e.name for e in entries if e.effects.support == level)
            if names:
                out.append(f"  {level.value} {kind} ({len(names)}): " + ", ".join(names))
    return ["support (damage-related text not modelled):", *out] if out else []


def untagged_lines(dataset: Dataset) -> list[str]:
    """Mods the saved export-plus does not list yet: tags and class unknown, they fit no
    weapon (a gun missing there fails the refresh until reference/weapon_tags.json has it)."""
    names = sorted(m.name for m in dataset.mods if m.compatibility_tags is None)
    if not names:
        return []
    return [
        "not in the saved export-plus (fit no weapon; re-save when it catches up):",
        f"  mods ({len(names)}): {_names(names)}",
    ]


def module_gap_lines(dataset: Dataset) -> list[str]:
    """Guns the saved wiki weapon modules do not list: forced procs and burst data unknown."""
    names = sorted(
        w.name for w in dataset.weapons if w.attacks and w.attacks[0].forced_procs is None
    )
    if not names:
        return []
    return [
        "not in the saved wiki weapon modules (forced procs unknown; re-save the modules):",
        f"  weapons ({len(names)}): {_names(names)}",
    ]


def blast_gap_lines(dataset: Dataset) -> list[str]:
    """Guns whose primary-fire blasts the saved wiki weapon modules leave open: the gun is
    not listed, or an AoE attack has no parent link (PLAN G49)."""
    names = sorted(dataset.blast_missing)
    if not names:
        return []
    return [
        "AoE attack with no parent link in the saved wiki weapon modules (primer blast "
        "unsure; re-save the modules, or add a reference/blasts.json row):",
        f"  weapons ({len(names)}): {_names(names)}",
    ]


def split_gap_lines(dataset: Dataset) -> list[str]:
    """Guns whose first attack has child attacks the normal-form shot keeps inside DE's
    summary: the summary is not their sum, or a child is not AoE."""
    names = sorted(dataset.split_left)
    if not names:
        return []
    return [
        "child attacks scored inside DE's summary (summary damage is not the attacks' sum, "
        "or a child is not AoE; shot not split into parts):",
        f"  weapons ({len(names)}): {_names(names)}",
    ]


def aura_lines(dataset: Dataset) -> list[str]:
    """Aura rows left out: DE's aura text changed or the aura is gone (G91)."""
    if not dataset.auras_changed:
        return []
    return [
        "aura text changed in the game files (left out of the advice; re-check the saved "
        "page and reference/aura_buffs.json `de_text`):",
        f"  auras ({len(dataset.auras_changed)}): {_names(dataset.auras_changed)}",
    ]


def incarnon_gap_lines(dataset: Dataset) -> list[str]:
    """Guns with an Incarnon attack but no perks from the saved pages."""
    have = {i.unique_name for i in dataset.incarnon}
    names = sorted(
        w.name
        for w in dataset.weapons
        if w.unique_name not in have and any("incarnon" in a.name.lower() for a in w.attacks)
    )
    if not names:
        return []
    return [
        "Incarnon attack but no saved perks (save the weapon's page; a native Incarnon gun's "
        f'page also gets a reference/wiki_pages.json row with feeds "{NATIVE_FEED}"):',
        f"  weapons ({len(names)}): {_names(names)}",
    ]


def charge_gap_lines(dataset: Dataset) -> list[str]:
    """Incarnon guns whose form's first attack has no IncarnonCharges in the saved wiki
    weapon modules: the form keeps the normal magazine and reload."""
    names = sorted(i.name for i in dataset.incarnon if i.charges is None)
    if not names:
        return []
    return [
        "Incarnon Form with no IncarnonCharges in the saved wiki weapon modules (form uses the "
        "normal magazine and reload; re-save the modules):",
        f"  weapons ({len(names)}): {_names(names)}",
    ]


def gauge_gap_lines(incarnon: Sequence[Incarnon]) -> list[str]:
    """Incarnon guns with no saved Genesis (or own) page fill count: their fights start in
    Incarnon Form with full charges, no normal-form lead-in."""
    names = sorted(i.name for i in incarnon if i.gauge is None)
    if not names:
        return []
    return [
        "Incarnon gun with no gauge fill count (fight starts in Incarnon Form; save "
        "cache/raw/wiki/<Name>_Incarnon_Genesis.wikitext):",
        f"  weapons ({len(names)}): {_names(names)}",
    ]


def source_lines(changes: list[str] | None) -> list[str]:
    if changes is None:
        return ["sources: not checked (offline)"]
    if not changes:
        return ["sources: DE and WFCD unchanged since the current dataset"]
    return ["sources changed since the current dataset: " + ", ".join(changes)]


def diff_lines(diff: EntryDiff, touched: list[RefRow], changed_on: str) -> list[str]:
    if diff.unavailable is not None:
        out = [
            f"entries: no comparison with the previous dataset ({diff.unavailable}); "
            "re-check every reference row"
        ]
    elif diff.empty:
        return ["entries: no new, changed or removed weapons, mods or arcanes"]
    else:
        out = ["entries since the previous dataset:"]
        for label, part in (
            ("new", diff.new),
            ("changed", diff.changed),
            ("removed", diff.removed),
        ):
            for kind, names in part.items():
                if names:
                    out.append(f"  {label} {kind} ({len(names)}): {_names(names)}")
        if diff.new.get("weapons"):
            out.append("  new weapons need their reference rows (headshot, main attack, fire data)")
    if touched:
        out.append(f"reference rows to re-check (data changed on {changed_on}):")
        out += [f"  {r.file}: {r.label} (verified {r.verified})" for r in touched]
    return out


def wiki_lines(raw_dir: Path, reference_dir: Path) -> list[str]:
    out = ["wiki pages to compare with their history (open, re-save changed ones):"]
    for p in pages(reference_dir):
        path = raw_dir / "wiki" / p.filename
        saved = saved_date(path) if path.is_file() else "MISSING"
        out.append(f"  [{p.impact}] {p.title} (saved {saved}) {p.history_url}")
        out.append(f"      feeds: {'; '.join(p.feeds)}")
    return out


def export_plus_lines(raw_dir: Path) -> list[str]:
    out = [f"export-plus files to compare with {export_plus.REPO_URL} (re-save changed ones):"]
    for name in export_plus.FILES:
        path = raw_dir / export_plus.DIR / name
        saved = saved_date(path) if path.is_file() else "MISSING"
        out.append(f"  {name} (saved {saved}) {export_plus.RAW_URL}/{name}")
    return out

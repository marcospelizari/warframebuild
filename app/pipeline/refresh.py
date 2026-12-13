"""`wfb refresh`: download, compare, build, validate, swap into gamedata/ (Q32/T1/T2/G48)."""

from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from app.gamedata import store
from app.gamedata.changes import Changes, read_changes
from app.gamedata.meta import Exclusion, Meta, SourceRecord
from app.pipeline import changes, check, images, publish, reference_rows, staged
from app.pipeline.build import build
from app.pipeline.build.effects import SwitchedOff
from app.pipeline.build.gaps import Established
from app.pipeline.sources import (
    SourceFile,
    de_export,
    export_plus,
    interrupted_saves,
    saved_until_failure,
    scan_downloaded,
    wfcd,
    write_sources,
)
from app.pipeline.sources.http import PoliteClient
from app.pipeline.sources.wiki import local as wiki_local

DOWNLOADED = [
    de_export.INDEX_PATH,
    *(f"de/{n}" for n in de_export.EXPORTS),
    *(f"wfcd/{n}" for n in wfcd.FILES),
]


@dataclass(frozen=True)
class Paths:
    raw: Path
    reference: Path
    gamedata: Path
    img: Path

    @classmethod
    def project(cls, root: Path) -> "Paths":
        return cls(root / "cache/raw", root / "reference", root / "gamedata", root / "cache/img")


@dataclass
class Report:
    meta: Meta
    previous: Meta | None
    source_changes: list[str] | None = None  # None = not checked (offline)
    diff: changes.EntryDiff = field(default_factory=changes.EntryDiff)
    patch: list[str] = field(default_factory=list)  # support drops + report path (U1)
    touched: list[reference_rows.RefRow] = field(default_factory=list)
    wiki: list[str] = field(default_factory=list)
    support: list[str] = field(default_factory=list)
    untagged: list[str] = field(default_factory=list)
    export_plus: list[str] = field(default_factory=list)
    image_failures: list[str] = field(default_factory=list)
    found: Changes | None = None  # entry changes since the previous dataset (U1)
    overrides_off: list[SwitchedOff] = field(default_factory=list)  # U2
    excluded_arcanes: list[Exclusion] = field(default_factory=list)  # U8: until WFCD lists them

    def needs_you(self) -> list[str]:
        """Hand work this refresh found, one line each (U12); [] when nothing needs a person."""
        out = [f"rewrite override {o.key}: its text changed" for o in self.overrides_off]
        for c in self.found.entries if self.found else []:
            if c.support_dropped:
                out.append(
                    f"{c.name} ({c.kind}) is now {c.support_after}: an override if it matters"
                )
        known = {e.unique_name for e in self.previous.excluded_weapons} if self.previous else set()
        out += [
            f"{e.name} has no builds: {e.reason}"
            for e in self.meta.excluded_weapons
            if e.unique_name not in known
        ]
        out += [f"{e.name} (arcane) left out: {e.reason}" for e in self.excluded_arcanes]
        if self.touched:
            out.append(f"re-check {len(self.touched)} reference rows (full report)")
        if self.wiki:
            out.append(
                "game files changed: compare the saved wiki pages and export-plus files with "
                "their history and re-save changed ones (full report)"
            )
        # Gap groups: a header line, then indented lines of names.
        for line in self.untagged:
            if line.startswith(" ") and out and out[-1].endswith(":"):
                out[-1] += f" {line.strip()}"
            elif line.startswith(" ") and out:
                out[-1] += f"; {line.strip()}"
            else:
                out.append(line)
        if self.image_failures:
            out.append(f"{len(self.image_failures)} picture downloads failed: run it again later")
        return out

    def lines(self) -> list[str]:
        out = check.source_lines(self.source_changes)
        out += self._dataset_lines(self.meta, self.previous)
        out += check.diff_lines(self.diff, self.touched, self.meta.changed_on)
        out += self.patch
        out += self.support
        out += self.untagged
        out += self.wiki
        out += self.export_plus
        if self.image_failures:
            out.append(f"{len(self.image_failures)} image downloads failed:")
            out += [f"  {f}" for f in self.image_failures]
        return out

    @staticmethod
    def _dataset_lines(m: Meta, p: Meta | None) -> list[str]:
        out = [
            f"dataset {m.dataset_hash} ({m.game_update}, fetched {m.fetched}, "
            f"changed {m.changed_on})"
        ]
        for key, value in m.counts.items():
            before = p.counts.get(key) if p else None
            delta = "" if before is None or before == value else f" (was {before})"
            out.append(f"  {key}: {value}{delta}")
        out.append("  excluded weapons:")
        out += [f"    {e.name}: {e.reason}" for e in m.excluded_weapons]
        out.append("  denied gun mods: " + ", ".join(f"{k} {v}" for k, v in m.denied_mods.items()))
        if p and p.dataset_hash == m.dataset_hash:
            out.append("  no data change")
        return out


def run(
    paths: Paths, *, offline: bool, fetch_images: bool, client: PoliteClient | None = None
) -> Report:
    """One refresh at a time: the lock covers the raw cache from download to publish."""
    paths.raw.mkdir(parents=True, exist_ok=True)
    with staged.exclusive(paths.raw / ".refresh.lock"):
        return _run(paths, offline=offline, fetch_images=fetch_images, client=client)


def _run(paths: Paths, *, offline: bool, fetch_images: bool, client: PoliteClient | None) -> Report:
    previous, previous_error = load_previous(paths.gamedata)
    before = changes.read_previous(_readable(paths.gamedata))
    # Fail early: nothing is downloaded while a hand-saved file is missing.
    saved_files = wiki_local.scan(paths.raw, paths.reference) + export_plus.scan(paths.raw)
    rows = reference_rows.reference_rows(paths.reference)  # bad dates fail before publishing
    changed_sources: list[str] | None = None
    saving: AbstractContextManager[list[SourceFile]]
    if offline:
        leftovers = interrupted_saves(paths.raw)
        if leftovers:
            raise RuntimeError(
                "an interrupted refresh left previous downloads aside "
                f"({', '.join(leftovers)}); which copy is good is unknown: "
                "run `wfb refresh` without --offline"
            )
        saving = nullcontext(scan_downloaded(paths.raw, DOWNLOADED))
    else:
        client = client or PoliteClient()
        fetched = de_export.fetch(client) + wfcd.fetch(client)
        changed_sources = check.changed(
            fetched,
            previous.meta.sources if previous else None,
            "previous dataset unreadable" if previous_error else "no current dataset",
        )
        saving = saved_until_failure(paths.raw, fetched)
    with saving as downloaded:
        files = sorted(downloaded + saved_files, key=lambda f: f.path)
        established = (
            Established.of_files(_readable(paths.gamedata))
            if previous is None and previous_error
            else Established.of(previous)
        )
        dataset = build(paths.raw, paths.reference, established)
        meta = publish.write(
            dataset,
            [_record(f) for f in files],
            paths.gamedata,
            previous.meta if previous else None,
            beside=changes.beside(before, changes.snapshot(dataset)),
        )
    write_sources(paths.raw, files)  # only once the new dataset is in place

    found = read_changes(paths.gamedata)
    assert found is not None  # just written
    report_path = None
    if before.dataset_hash != meta.dataset_hash:  # a new step, not a re-run on the same data
        report_path = changes.write_report(
            found, paths.raw.parent, meta.changed_on, dataset.overrides_off
        )
    diff = changes.entry_diff(found)
    report = Report(
        meta=meta,
        previous=previous.meta if previous else None,
        source_changes=changed_sources,
        diff=diff,
        patch=changes.summary_lines(found, report_path, dataset.overrides_off),
        found=found,
        overrides_off=dataset.overrides_off,
        excluded_arcanes=dataset.excluded_arcanes,
        touched=reference_rows.touched_rows(rows, diff),
        support=check.support_lines(dataset),
        untagged=check.untagged_lines(dataset)
        + check.module_gap_lines(dataset)
        + check.incarnon_gap_lines(dataset)
        + check.charge_gap_lines(dataset)
        + check.gauge_gap_lines(dataset.incarnon)
        + check.blast_gap_lines(dataset)
        + check.split_gap_lines(dataset)
        + check.aura_lines(dataset),
        # After a game update the hand-saved files need a look too.
        wiki=check.wiki_lines(paths.raw, paths.reference) if changed_sources else [],
        export_plus=check.export_plus_lines(paths.raw) if changed_sources else [],
    )
    if fetch_images and client is not None:
        report.image_failures = images.fetch_missing(
            client,
            images.weapon_pictures([*dataset.weapons, *dataset.melee], paths.img)
            + images.item_pictures("mods", dataset.mods, paths.img)
            + images.item_pictures("arcanes", dataset.arcanes, paths.img),
        )
    return report


def _readable(gamedata: Path) -> Path:
    """gamedata/, or its `.old` copy after a crash between the swap renames."""
    return gamedata if gamedata.exists() else publish.backup_dir(gamedata)


def load_previous(gamedata: Path) -> tuple[store.GameData | None, str | None]:
    """(dataset, None), (None, None) on first run, or (None, reason) when unreadable.

    Read-only: after a crash between the swap renames, reads the `.old` copy that
    publish.write will restore under its lock.
    """
    source = _readable(gamedata)
    if not (source / "meta.json").exists():
        return None, None
    try:
        return store.load(source), None
    except (OSError, ValueError) as error:
        return None, str(error).splitlines()[0]


def _record(f: SourceFile) -> SourceRecord:
    return SourceRecord(path=f.path, url=f.url, retrieved=f.retrieved, sha256_16=f.sha256_16)


def check_lines(paths: Paths, *, offline: bool) -> list[str]:
    """`wfb check`: after a game update, what changed upstream and what to re-check."""
    current, error = load_previous(paths.gamedata)
    if current is None:
        raise RuntimeError(error or "no gamedata/ yet: run `uv run wfb refresh`")
    meta = current.meta
    changes = None if offline else check.source_changes(PoliteClient(), meta.sources)
    lines = check.source_lines(changes)
    rows = reference_rows.reference_rows(paths.reference)
    lines += reference_rows.stale_lines(
        reference_rows.stale_rows(rows, meta.changed_on), meta.changed_on
    )
    lines += check.wiki_lines(paths.raw, paths.reference)
    lines += check.export_plus_lines(paths.raw)
    lines += check.gauge_gap_lines(current.incarnon)
    lines += [f"no builds for {e.name}: {e.reason}" for e in meta.excluded_weapons]  # U7
    if changes:
        lines.append("next: `uv run wfb refresh`, then re-check the rows it lists")
    return lines

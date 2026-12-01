"""Resume an interrupted build-all (PLAN G121).

A run writes each weapon's builds as it finishes into the hidden `.<id>.tmp` folder. At the
next start these files move to `.<id>.resume`, which a run of the same release key reuses
when the current release is still the one it started from: same inputs, and the search is
deterministic, so a finished weapon is reused instead of searched again. A file that does
not parse (cut off mid-write) is searched again. A run with other inputs (another flag)
leaves other ids' folders alone; every one is removed once a release is published.
"""

import shutil
from collections.abc import Callable, Iterator
from pathlib import Path

from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee_builds import MeleeWeaponBuilds
from app.gamedata.release import MELEE
from app.pipeline.publish import dump
from app.pipeline.search_pool import Stored

FOLDERS: tuple[tuple[str, type[WeaponBuilds] | type[MeleeWeaponBuilds]], ...] = (
    ("builds", WeaponBuilds),
    (MELEE, MeleeWeaponBuilds),
)
STARTED_FROM = "previous"


def take(releases: Path, rid: str, previous: Path | None) -> dict[str, Stored]:
    """The weapons an interrupted run of release `rid` finished, by slug; prepares the
    folder this run's finished weapons are kept in. The caller holds the build-all lock."""
    for temp in releases.glob(".*.tmp"):
        _stash(temp, releases / f"{temp.name.removesuffix('.tmp')}.resume")
    folder = releases / f".{rid}.resume"
    start = previous.name if previous is not None else ""
    mark = folder / STARTED_FROM
    if folder.is_dir() and (not mark.is_file() or mark.read_text() != start):
        shutil.rmtree(folder)
    out: dict[str, Stored] = {}
    for name, model in FOLDERS:
        for f in sorted((folder / name).glob("*.json")) if folder.is_dir() else []:
            try:
                out[f.stem] = model.model_validate_json(f.read_bytes())
            except ValueError:
                f.unlink()
    folder.mkdir(exist_ok=True)
    mark.write_text(start)
    return out


def clear(releases: Path) -> None:
    """After a publish: every run's folder starts from an older release now."""
    for folder in releases.glob(".*.resume"):
        shutil.rmtree(folder)


def _stash(temp: Path, folder: Path) -> None:
    """Move the weapon files of an interrupted run's `temp` folder into `folder`."""
    for name, _ in FOLDERS:
        files = sorted((temp / name).glob("*.json")) if (temp / name).is_dir() else []
        if files:
            (folder / name).mkdir(parents=True, exist_ok=True)
        for f in files:
            f.replace(folder / name / f.name)


def keep(releases: Path, rid: str) -> Callable[[Iterator[Stored]], Path]:
    """A shard's consumer (`build-all --shard`): each finished weapon's builds into the run's
    `.<rid>.tmp`, as a stopped run leaves them, for a later run of the release to resume."""
    temp = releases / f".{rid}.tmp"

    def write(builds: Iterator[Stored]) -> Path:
        for b in builds:
            folder = temp / (MELEE if isinstance(b, MeleeWeaponBuilds) else "builds")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{b.slug}.json").write_bytes(dump(b))
        return temp

    return write

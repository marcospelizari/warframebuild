"""Resume an interrupted build-all (PLAN G121).

A run writes each weapon's builds as it finishes into the hidden `.<id>.tmp` folder. At the
next start these files move to `.<id>.resume`, which a run of the same release key reuses
when the current release is still the one it started from: same inputs, and the search is
deterministic, so a finished weapon is reused instead of searched again. A file that does
not parse (cut off mid-write) is searched again. A run with other inputs (another flag)
leaves other ids' folders alone; every one is removed once a release is published. Each
shard (`keep`) records the release it started from; shards put together that started from
different releases are refused (wiki reviews/deep_review_01 R4). A shard also keeps each
weapon's search seconds (`costs.FOLDER`, G167).
"""

import shutil
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee.builds import MeleeWeaponBuilds
from app.gamedata.release import MELEE
from app.pipeline import costs
from app.pipeline.publish import dump
from app.pipeline.release_writer import ReleaseError
from app.pipeline.search_pool import Stored

FOLDERS: tuple[tuple[str, type[WeaponBuilds] | type[MeleeWeaponBuilds]], ...] = (
    ("builds", WeaponBuilds),
    (MELEE, MeleeWeaponBuilds),
)
STARTED_FROM = "previous"
SHARDS = "shards"  # one file per shard, `<i>-of-<n>`: the release it started from


class MixedShards(ReleaseError):
    pass


def take(releases: Path, rid: str, previous: Path | None) -> dict[str, Stored]:
    """The weapons an interrupted run of release `rid` finished, by slug; prepares the
    folder this run's finished weapons are kept in. The caller holds the build-all lock."""
    for temp in releases.glob(".*.tmp"):
        _stash(temp, releases / f"{temp.name.removesuffix('.tmp')}.resume")
    folder = releases / f".{rid}.resume"
    start = previous.name if previous is not None else ""
    mark = folder / STARTED_FROM
    shards = _shard_starts(folder / SHARDS)
    if len(set(shards.values())) > 1:
        named = ", ".join(f"{s}: {p or 'none'}" for s, p in sorted(shards.items()))
        raise MixedShards(
            f"shards of release {rid} started from different previous releases ({named}); "
            f"delete {folder} and download one run's shards again"
        )
    # a shard's own mark, else the stopped run's (a shard's `.resume` may come from another)
    started = set(shards.values()) or ({mark.read_text()} if mark.is_file() else set())
    if folder.is_dir() and started != {start}:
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


def seconds(releases: Path, rid: str) -> dict[str, float]:
    """The search seconds an interrupted run of release `rid` kept (after `take`)."""
    return costs.read_folder(releases / f".{rid}.resume")


def clear(releases: Path) -> None:
    """After a publish: every run's folder starts from an older release now."""
    for folder in releases.glob(".*.resume"):
        shutil.rmtree(folder)


def _shard_starts(folder: Path) -> dict[str, str]:
    return {f.name: f.read_text() for f in sorted(folder.glob("*"))} if folder.is_dir() else {}


def _stash(temp: Path, folder: Path) -> None:
    """Move the weapon files and shard marks of an interrupted run's `temp` folder into
    `folder`."""
    for name in (*(n for n, _ in FOLDERS), SHARDS, costs.FOLDER):
        pattern = "*.json" if name in dict(FOLDERS) else "*"
        files = sorted((temp / name).glob(pattern)) if (temp / name).is_dir() else []
        if files:
            (folder / name).mkdir(parents=True, exist_ok=True)
        for f in files:
            f.replace(folder / name / f.name)


def keep(
    releases: Path,
    rid: str,
    previous: Path | None,
    shard: tuple[int, int],
    spent: Mapping[str, float],
) -> Callable[[Iterator[Stored]], Path]:
    """A shard's consumer (`build-all --shard`): each finished weapon's builds into the run's
    `.<rid>.tmp`, as a stopped run leaves them, for a later run of the release to resume,
    with the release the shard started from (`SHARDS`) and its seconds from `spent`."""
    temp = releases / f".{rid}.tmp"
    (temp / SHARDS).mkdir(parents=True, exist_ok=True)
    mark = temp / SHARDS / f"{shard[0]}-of-{shard[1]}"
    mark.write_text(previous.name if previous is not None else "")

    def write(builds: Iterator[Stored]) -> Path:
        for b in builds:
            folder = temp / (MELEE if isinstance(b, MeleeWeaponBuilds) else "builds")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{b.slug}.json").write_bytes(dump(b))
            if b.slug in spent:
                costs.keep(temp, b.slug, spent[b.slug])
        return temp

    return write

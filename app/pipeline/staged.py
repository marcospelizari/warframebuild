"""Folders replaced as a whole: fill a staging sibling, validate, swap in (E12).

The swap is two renames (target -> backup, staging -> target). A crash between them
leaves only the backup; `recover` restores it before anything else, and the backup is
removed only once the new folder is in place. A lock file keeps two writers apart.
"""

import os
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path


class StoreError(RuntimeError):
    pass


def move(src: Path, dst: Path) -> None:
    """The one rename every swap and file write here goes through (the tests' crash seam)."""
    os.replace(src, dst)


@contextmanager
def exclusive(path: Path, job: str = "refresh") -> Iterator[None]:
    """Lock file created with O_EXCL; a second holder fails instead of waiting."""
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise StoreError(
            f"{path} exists: another {job} is running, or one crashed (then delete the file)"
        ) from None
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


@dataclass(frozen=True)
class Slot:
    """A folder and its hidden siblings; `lock` None: the caller holds a wider lock."""

    target: Path
    staging: Path
    backup: Path
    lock: Path | None

    @classmethod
    def beside(
        cls, target: Path, staging: str = "staging", backup: str = "old", locked: bool = True
    ) -> "Slot":
        def sibling(suffix: str) -> Path:
            return target.with_name(f".{target.name}.{suffix}")

        return cls(target, sibling(staging), sibling(backup), sibling("lock") if locked else None)


def recover(slot: Slot) -> None:
    """Finish or undo an interrupted swap; never deletes the only copy."""
    if slot.backup.exists():
        if slot.target.exists():
            shutil.rmtree(slot.backup)  # swap had completed; leftover backup
        else:
            move(slot.backup, slot.target)  # crash between the renames: restore


def swap_in[T](
    slot: Slot,
    fill: Callable[[Path], T],
    validate: Callable[[Path], object] = lambda _: None,
    *,
    job: str = "refresh",
    keep_failed: bool = True,
    sync: bool = False,
) -> T:
    """Recover, fill a fresh staging folder, validate it, swap it in; returns `fill`'s value.

    On failure the target stays as it was; staging stays too unless `keep_failed` is False.
    `sync`: fsync the staged files before the swap and the parent folder after it.
    """
    slot.target.parent.mkdir(parents=True, exist_ok=True)
    with exclusive(slot.lock, job) if slot.lock else nullcontext():
        recover(slot)
        shutil.rmtree(slot.staging, ignore_errors=True)  # left by a crash
        slot.staging.mkdir(parents=True)
        try:
            result = fill(slot.staging)
            validate(slot.staging)
        except BaseException:
            if not keep_failed:
                shutil.rmtree(slot.staging, ignore_errors=True)
            raise
        if sync:
            sync_tree(slot.staging)
        if slot.target.exists():
            move(slot.target, slot.backup)
        move(slot.staging, slot.target)
        if sync:
            sync_dir(slot.target.parent)
        if slot.backup.exists():
            shutil.rmtree(slot.backup)
    return result


def write_file(path: Path, data: bytes, *, sync: bool = False) -> None:
    """Write via `.<name>.part` and rename, so a reader never sees a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.part")
    part.write_bytes(data)
    if sync:
        _sync_file(part)
    move(part, path)
    if sync:
        sync_dir(path.parent)


def sync_tree(folder: Path) -> None:
    for path in sorted(folder.rglob("*")):
        (sync_dir if path.is_dir() else _sync_file)(path)
    sync_dir(folder)


def sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _sync_file(path: Path) -> None:
    with path.open("rb") as f:
        os.fsync(f.fileno())

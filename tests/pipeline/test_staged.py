from collections.abc import Callable
from pathlib import Path

import pytest

from app.pipeline import staged


def _slot(tmp_path: Path) -> staged.Slot:
    target = tmp_path / "data"
    target.mkdir()
    (target / "a.txt").write_text("old")
    return staged.Slot.beside(target)


def _fill(text: str = "new") -> Callable[[Path], str]:
    def fill(folder: Path) -> str:
        (folder / "a.txt").write_text(text)
        return text

    return fill


def _crash(*, src_suffix: str) -> Callable[[Path, Path], None]:
    real = staged.move

    def move(src: Path, dst: Path) -> None:
        if src.name.endswith(src_suffix):
            raise OSError("simulated crash")
        real(src, dst)

    return move


def test_swap_replaces_the_folder_and_returns_fills_value(tmp_path: Path) -> None:
    slot = _slot(tmp_path)
    assert staged.swap_in(slot, _fill()) == "new"
    assert (slot.target / "a.txt").read_text() == "new"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["data"]


def test_first_swap_creates_the_folder_and_its_parent(tmp_path: Path) -> None:
    slot = staged.Slot.beside(tmp_path / "deep" / "data")
    staged.swap_in(slot, _fill())
    assert (slot.target / "a.txt").read_text() == "new"


def test_slot_names_its_siblings(tmp_path: Path) -> None:
    slot = staged.Slot.beside(tmp_path / "r", "tmp", "tmp.old", locked=False)
    assert (slot.staging.name, slot.backup.name, slot.lock) == (".r.tmp", ".r.tmp.old", None)
    locked = staged.Slot.beside(tmp_path / "g")
    assert locked.lock == tmp_path / ".g.lock"


@pytest.mark.parametrize("keep_failed", [True, False])
def test_failure_while_writing_staging_keeps_the_target(tmp_path: Path, keep_failed: bool) -> None:
    slot = _slot(tmp_path)

    def fill(folder: Path) -> None:
        (folder / "half.txt").write_text("x")
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        staged.swap_in(slot, fill, keep_failed=keep_failed)
    assert (slot.target / "a.txt").read_text() == "old"
    assert slot.staging.exists() is keep_failed
    assert slot.lock is not None and not slot.lock.exists()


@pytest.mark.parametrize("keep_failed", [True, False])
def test_validation_failure_keeps_the_target(tmp_path: Path, keep_failed: bool) -> None:
    slot = _slot(tmp_path)

    def validate(folder: Path) -> None:
        raise ValueError(f"bad {(folder / 'a.txt').read_text()}")

    with pytest.raises(ValueError, match="bad new"):
        staged.swap_in(slot, _fill(), validate, keep_failed=keep_failed)
    assert (slot.target / "a.txt").read_text() == "old"
    assert slot.staging.exists() is keep_failed
    assert not slot.backup.exists()


def test_crash_between_the_renames_leaves_the_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slot = _slot(tmp_path)
    monkeypatch.setattr(staged, "move", _crash(src_suffix=".staging"))
    with pytest.raises(OSError, match="simulated crash"):
        staged.swap_in(slot, _fill())
    assert not slot.target.exists()
    assert (slot.backup / "a.txt").read_text() == "old"
    assert slot.lock is not None and not slot.lock.exists()


def test_next_run_restores_a_half_swap_then_publishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slot = _slot(tmp_path)
    monkeypatch.setattr(staged, "move", _crash(src_suffix=".staging"))
    with pytest.raises(OSError):
        staged.swap_in(slot, _fill())
    monkeypatch.undo()
    seen: list[str] = []

    def validate(folder: Path) -> None:
        seen.append((slot.target / "a.txt").read_text())  # restored before the new write

    staged.swap_in(slot, _fill("again"), validate)
    assert seen == ["old"]
    assert (slot.target / "a.txt").read_text() == "again"
    assert not slot.backup.exists()


def test_recover_restores_a_half_swap(tmp_path: Path) -> None:
    slot = _slot(tmp_path)
    staged.move(slot.target, slot.backup)
    staged.recover(slot)
    assert (slot.target / "a.txt").read_text() == "old"
    assert not slot.backup.exists()


def test_recover_drops_the_backup_of_a_finished_swap(tmp_path: Path) -> None:
    slot = _slot(tmp_path)
    slot.backup.mkdir()
    (slot.backup / "a.txt").write_text("older")
    staged.recover(slot)
    assert (slot.target / "a.txt").read_text() == "old"
    assert not slot.backup.exists()


def test_stale_staging_from_a_crash_is_removed_first(tmp_path: Path) -> None:
    slot = _slot(tmp_path)
    slot.staging.mkdir()
    (slot.staging / "stale.txt").write_text("x")

    def fill(folder: Path) -> list[str]:
        return [p.name for p in folder.iterdir()]

    assert staged.swap_in(slot, fill) == []
    assert not (slot.target / "stale.txt").exists()


def test_second_writer_is_refused_and_the_lock_left_alone(tmp_path: Path) -> None:
    slot = _slot(tmp_path)
    assert slot.lock is not None
    slot.lock.write_text("123")
    with pytest.raises(staged.StoreError, match="another fixtures write is running"):
        staged.swap_in(slot, _fill(), job="fixtures write")
    assert slot.lock.read_text() == "123"
    assert (slot.target / "a.txt").read_text() == "old"
    assert not slot.staging.exists()


def test_synced_swap_without_lock(tmp_path: Path) -> None:
    slot = staged.Slot.beside(tmp_path / "data", locked=False)
    staged.swap_in(slot, _fill(), sync=True)
    staged.swap_in(slot, _fill("twice"), sync=True)
    assert (slot.target / "a.txt").read_text() == "twice"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["data"]


@pytest.mark.parametrize("sync", [False, True])
def test_write_file_replaces_whole(tmp_path: Path, sync: bool) -> None:
    path = tmp_path / "sub" / "f.json"
    staged.write_file(path, b"one", sync=sync)
    staged.write_file(path, b"two", sync=sync)
    assert path.read_bytes() == b"two"
    assert [p.name for p in path.parent.iterdir()] == ["f.json"]


def test_write_file_crash_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "f.json"
    path.write_bytes(b"old")
    monkeypatch.setattr(staged, "move", _crash(src_suffix=".part"))
    with pytest.raises(OSError, match="simulated crash"):
        staged.write_file(path, b"new")
    assert path.read_bytes() == b"old"
    monkeypatch.undo()
    staged.write_file(path, b"new")  # the stale part file is overwritten
    assert path.read_bytes() == b"new"
    assert [p.name for p in tmp_path.iterdir()] == ["f.json"]

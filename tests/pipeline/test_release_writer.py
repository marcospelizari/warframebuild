import gzip
import json
import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee.builds import MeleeBuild, MeleeWeaponBuilds
from app.gamedata.release import AnswerKind, Release, StaleRelease, current, open_current
from app.gamedata.store import GameData, load
from app.pipeline import answer_files, release_writer
from tests.conftest import stub_answer

ROOT = Path(__file__).resolve().parents[2]
DATASET = load(ROOT / "gamedata").meta.dataset_hash


def _builds(*slugs: str) -> list[WeaponBuilds]:
    return [WeaponBuilds(weapon=f"/{s}", slug=s, variants=[], elements=[]) for s in slugs]


def _key(budget: int) -> release_writer.Key:
    return release_writer.Key(DATASET, "ref", "calc", budget)


def _sources(tmp_path: Path) -> tuple[Path, Path]:
    reference = tmp_path / "reference"
    reference.mkdir()
    (reference / "enemies.json").write_text("[]")
    return ROOT / "gamedata", reference


def test_publish_writes_the_release_and_points_current_at_it(tmp_path: Path) -> None:
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    folder = release_writer.publish(
        releases, _key(1), gamedata, reference, _builds("a", "b"), {"a", "b"}, answer=stub_answer
    )
    assert current(releases) == folder == releases / _key(1).id
    assert sorted(p.name for p in (folder / "builds").iterdir()) == ["a.json", "b.json"]
    assert (folder / "gamedata/meta.json").exists()
    assert (folder / "reference/enemies.json").exists()
    assert '"weapons": 2' in (folder / "manifest.json").read_text()


def test_missing_builds_leave_current_unchanged(tmp_path: Path) -> None:
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    first = release_writer.publish(
        releases, _key(1), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
    )
    with pytest.raises(release_writer.ReleaseError, match="missing"):
        release_writer.publish(
            releases, _key(2), gamedata, reference, _builds("a"), {"a", "b"}, answer=stub_answer
        )
    assert current(releases) == first
    assert not (releases / _key(2).id).exists()


def test_interrupted_run_leaves_current_unchanged(tmp_path: Path) -> None:
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    first = release_writer.publish(
        releases, _key(1), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
    )

    def crashing() -> Iterator[WeaponBuilds]:
        yield from _builds("a")
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        release_writer.publish(
            releases, _key(2), gamedata, reference, crashing(), {"a", "b"}, answer=stub_answer
        )
    assert current(releases) == first


def test_only_the_last_two_releases_stay(tmp_path: Path) -> None:
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    for budget in (1, 2, 3):
        release_writer.publish(
            releases, _key(budget), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
        )
    kept = {p.name for p in releases.iterdir() if p.is_dir() and not p.name.startswith(".")}
    assert kept == {_key(2).id, _key(3).id}


def test_pruning_keeps_the_release_served_before_the_switch(tmp_path: Path) -> None:
    """Deep review 01 R10: the release `current` named before a publish (what a running
    server still serves) stays, however old its folder is."""
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    for budget in (1, 2):
        release_writer.publish(
            releases, _key(budget), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
        )
    (releases / "current").write_text(_key(1).id + "\n")  # served: the older folder
    os.utime(releases / _key(1).id, (0, 0))
    release_writer.publish(
        releases, _key(3), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
    )
    kept = {p.name for p in releases.iterdir() if p.is_dir() and not p.name.startswith(".")}
    assert kept == {_key(1).id, _key(3).id}


def test_key_changes_with_every_part() -> None:
    base = release_writer.Key("d", "r", "c", 1)
    others = [
        release_writer.Key("x", "r", "c", 1),
        release_writer.Key("d", "x", "c", 1),
        release_writer.Key("d", "r", "x", 1),
        release_writer.Key("d", "r", "c", 2),
        release_writer.Key("d", "r", "c", 1, melee="m"),
    ]
    assert len({base.id, *(k.id for k in others)}) == 6


def test_same_key_again_replaces_the_release_in_place(tmp_path: Path) -> None:
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    release_writer.publish(
        releases, _key(1), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
    )
    folder = release_writer.publish(
        releases, _key(1), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
    )
    assert current(releases) == folder
    assert (folder / "builds/a.json").exists()
    assert {p.name for p in releases.iterdir()} == {"current", _key(1).id}


def test_leftovers_of_a_crash_are_cleaned_and_the_live_copy_restored(tmp_path: Path) -> None:
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    release_writer.publish(
        releases, _key(1), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
    )
    (releases / _key(1).id).rename(releases / f".{_key(1).id}.tmp.old")  # crash mid-swap
    (releases / ".other.tmp").mkdir()
    release_writer.publish(
        releases, _key(2), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
    )
    names = {p.name for p in releases.iterdir()}
    assert names == {"current", _key(1).id, _key(2).id}


def _half_swapped(tmp_path: Path) -> Path:
    """A same-id republish that crashed between its two renames: `current` names a folder
    that is only the backup (deep review 01 R3)."""
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    release_writer.publish(
        releases, _key(1), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
    )
    (releases / _key(1).id).rename(releases / f".{_key(1).id}.tmp.old")
    folder = current(releases)
    assert folder is not None and not folder.exists()
    return releases


def test_recover_restores_the_release_current_names(tmp_path: Path) -> None:
    releases = _half_swapped(tmp_path)
    assert release_writer.recover_idle(releases)
    folder = current(releases)
    assert folder is not None and (folder / "builds/a.json").is_file()
    assert not (releases / ".lock").exists()


def test_recover_at_app_start_waits_for_a_running_build_all(tmp_path: Path) -> None:
    releases = _half_swapped(tmp_path)
    (releases / ".lock").write_text("1")  # a build-all is running: it recovers itself
    assert not release_writer.recover_idle(releases)
    assert (releases / f".{_key(1).id}.tmp.old").is_dir()


def test_a_release_whose_gamedata_differs_from_its_key_is_refused(tmp_path: Path) -> None:
    _, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    stale = release_writer.Key("0" * 16, "ref", "calc", 1)
    with pytest.raises(release_writer.ReleaseError, match="changed during the run"):
        release_writer.publish(
            releases, stale, ROOT / "gamedata", reference, _builds("a"), {"a"}, answer=stub_answer
        )
    assert current(releases) is None


def _melee(slug: str) -> MeleeWeaponBuilds:
    build = MeleeBuild(
        mode="throw",
        faction=None,
        element=None,
        mods=["/m"],
        exilus=None,
        arcane=None,
        score=1.5,
        status="best_found",
        evaluations=3,
        forma=None,
    )
    return MeleeWeaponBuilds(
        weapon=f"/{slug}", slug=slug, polarities_unknown=True, builds=[build], elements=[]
    )


def _with_melee(tmp_path: Path) -> Path:
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    key = release_writer.Key(DATASET, "ref", "calc", 1, melee="mcalc")
    stored: list[WeaponBuilds | MeleeWeaponBuilds] = [*_builds("a"), _melee("m")]
    release_writer.publish(
        releases,
        key,
        gamedata,
        reference,
        stored,
        {"a"},
        melee={"m"},
        melee_keys={"m": "k"},
        answer=stub_answer,
    )
    return releases


def test_melee_builds_round_trip_through_a_release(tmp_path: Path) -> None:
    """G96: `melee/<slug>.json` beside `builds/`, its own version and input keys."""
    releases = _with_melee(tmp_path)
    folder = current(releases)
    assert folder is not None
    assert [p.name for p in (folder / "melee").iterdir()] == ["m.json"]
    assert [p.name for p in (folder / "builds").iterdir()] == ["a.json"]
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["melee_calculator_version"] == "mcalc"
    assert (manifest["melee_weapons"], manifest["melee_builds"]) == (1, {"best_found": 1})
    assert json.loads((folder / "melee_inputs.json").read_text()) == {"m": "k"}
    served = open_current(releases, "calc", "mcalc", "", "")
    assert served is not None and served.melee
    assert served.melee_builds("m") == _melee("m")


def test_a_melee_version_mismatch_still_serves_the_guns(tmp_path: Path) -> None:
    """Melee code changed since the release: guns served, melee marked stale."""
    releases = _with_melee(tmp_path)
    served = open_current(releases, "calc", "other", "", "")
    assert served is not None and not served.melee
    assert served.builds("a").slug == "a"
    with pytest.raises(StaleRelease):
        served.melee_builds("m")
    with pytest.raises(StaleRelease):  # a gun version mismatch still stops serving
        open_current(releases, "other", "mcalc", "", "")


def test_missing_melee_builds_leave_current_unchanged(tmp_path: Path) -> None:
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    key = release_writer.Key(DATASET, "ref", "calc", 1, melee="mcalc")
    with pytest.raises(release_writer.ReleaseError, match="melee do not match"):
        release_writer.publish(
            releases, key, gamedata, reference, _builds("a"), {"a"}, melee={"m"}, answer=stub_answer
        )
    assert current(releases) is None


def test_every_weapon_has_its_stored_answer(tmp_path: Path) -> None:
    """G101 R6: `answers/<kind>/<slug>.json.gz`, one per gun and melee weapon."""
    folder = current(_with_melee(tmp_path))
    assert folder is not None
    found = sorted(p.relative_to(folder).as_posix() for p in (folder / "answers").glob("*/*"))
    assert found == ["answers/guns/a.json.gz", "answers/melee/m.json.gz"]
    body = json.loads(gzip.decompress((folder / found[0]).read_bytes()))
    assert body == {"release": folder.name, "weapon": {"slug": "a"}}


def _no_answer(data: GameData, served: Release, kind: AnswerKind, slug: str) -> bytes:
    return stub_answer(data, served, kind, "other" if slug == "b" else slug)


def test_a_wrong_or_missing_answer_leaves_current_unchanged(tmp_path: Path) -> None:
    gamedata, reference = _sources(tmp_path)
    releases = tmp_path / "releases"
    first = release_writer.publish(
        releases, _key(1), gamedata, reference, _builds("a"), {"a"}, answer=stub_answer
    )
    with pytest.raises(answer_files.AnswerError, match="not this release's answer for b"):
        release_writer.publish(
            releases, _key(2), gamedata, reference, _builds("a", "b"), {"a", "b"}, answer=_no_answer
        )
    assert current(releases) == first
    folder = tmp_path / "copy"
    shutil.copytree(first, folder)
    (folder / "answers/guns/a.json.gz").unlink()
    with pytest.raises(answer_files.AnswerError, match=r"missing \['answers/guns/a.json.gz'\]"):
        answer_files.validate(folder, first.name, [(AnswerKind.GUNS, "a")])

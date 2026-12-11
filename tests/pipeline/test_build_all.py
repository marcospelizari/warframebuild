import dataclasses
import filecmp
import gzip
import hashlib
import json
import multiprocessing
import os
import shutil
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Any

import pytest

from app.api.app import IMG
from app.gamedata import store
from app.gamedata.builds import WeaponBuilds
from app.gamedata.release import current, open_current
from app.gamedata.store import GameData, load
from app.optimize.build_tasks import Search, SearchKind
from app.optimize.fight.candidates import fits
from app.pipeline import (
    build_all,
    costs,
    frozen_data,
    melee_inputs,
    refresh,
    release_writer,
    resume,
    search_pool,
    stored,
    triage,
    workers,
)
from app.pipeline.build_all.plan import slowest_first
from app.pipeline.gun_inputs import HASHED, INPUTS, NOT_READ, PARTS, gun_keys
from app.pipeline.kept import gun_builds
from app.pipeline.kept import gun_kept as kept_build
from app.pipeline.melee_inputs import melee_keys
from app.pipeline.publish import StoreError
from app.pipeline.refresh import Paths as RefreshPaths
from tests.conftest import ANSWER

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_GAMEDATA = ROOT / "tests/fixtures/gamedata"
HORNET = "/Lotus/Upgrades/Mods/Pistol/WeaponDamageAmountMod"


def _paths(tmp_path: Path, name: str, gamedata: Path | None = None) -> build_all.Paths:
    p = build_all.Paths.project(ROOT)
    return build_all.Paths(gamedata or p.gamedata, p.reference, tmp_path / name, p.app, IMG)


def _same_tree(a: Path, b: Path) -> bool:
    cmp = filecmp.dircmp(a, b)
    if cmp.left_only or cmp.right_only or cmp.funny_files:
        return False
    _, mismatch, errors = filecmp.cmpfiles(a, b, cmp.common_files, shallow=False)
    return not mismatch and not errors and all(_same_tree(a / d, b / d) for d in cmp.common_dirs)


def test_shards_resumed_together_give_the_unsharded_release(tmp_path: Path) -> None:
    """GitHub build-all (wiki buildAll_10 §6): each shard searches its share on its own
    machine; their kept builds put together resume into the release a single run makes."""
    whole = _paths(tmp_path, "whole", FIXTURE_GAMEDATA)
    build_all.run(whole, workers=2, budget=1)
    merged = _paths(tmp_path, "merged", FIXTURE_GAMEDATA)
    merged.releases.mkdir()
    for i in range(3):
        part = _paths(tmp_path, f"shard{i}", FIXTURE_GAMEDATA)
        lines = build_all.run(part, workers=2, budget=1, shard=(i, 3))
        assert lines[0].startswith(f"shard {i}/3 of release ")
        assert current(part.releases) is None  # no release on a shard
        shutil.copytree(part.releases, merged.releases, dirs_exist_ok=True)
    plan = build_all.run(merged, budget=1, plan=True)
    assert plan[-1] == "todo=0"
    build_all.run(merged, workers=2, budget=1)
    a, b = current(whole.releases), current(merged.releases)
    assert a is not None and b is not None
    assert a.name == b.name
    assert _same_tree(a, b)
    # every weapon's search seconds, carried from the shards (G167)
    data = load(FIXTURE_GAMEDATA)
    slugs = {w.slug for w in data.weapons} | {w.slug for w in data.melee}
    assert set(costs.read(merged.releases)) == set(costs.read(whole.releases)) == slugs


def test_a_re_run_shard_searches_only_its_own_weapons(tmp_path: Path) -> None:
    """G167: GitHub's "Re-run failed jobs" gives a shard only its own earlier builds; its
    share is chosen before they are taken off, so it is not another shard's."""
    part = _paths(tmp_path, "shard", FIXTURE_GAMEDATA)
    lines: list[str] = []
    build_all.run(part, workers=2, budget=1, shard=(1, 3), progress=lines.append)
    searched = [x.split()[1] for x in lines[1:]]
    assert searched
    again: list[str] = []
    build_all.run(part, workers=2, budget=1, shard=(1, 3), progress=again.append)
    assert len(again) == 1 and "0 to gate or search; " in again[0]


def test_two_runs_give_byte_identical_releases(tmp_path: Path) -> None:
    """E3/G16, across worker counts; budget 1 and the fixture guns keep it quick (the shard
    advice scores every build whatever the budget)."""
    one, two = _paths(tmp_path, "one", FIXTURE_GAMEDATA), _paths(tmp_path, "two", FIXTURE_GAMEDATA)
    seed = os.environ.get("PYTHONHASHSEED")
    lines: list[str] = []
    build_all.run(one, workers=2, budget=1, progress=lines.append)
    build_all.run(two, workers=3, budget=1)
    a, b = current(one.releases), current(two.releases)
    assert a is not None and b is not None
    assert a.name == b.name
    assert _same_tree(a, b)
    data = load(FIXTURE_GAMEDATA)
    guns, melee = {w.slug for w in data.weapons}, {w.slug for w in data.melee}
    assert {p.stem for p in (a / "builds").glob("*.json")} == guns
    assert {p.stem for p in (a / "melee").glob("*.json")} == melee
    served = open_current(one.releases)  # answers made on the workers = made here (R6)
    assert served is not None
    for kind, slugs in (("guns", guns), ("melee", melee)):
        for slug in slugs:
            stored = gzip.decompress(served.answer(kind, slug))  # type: ignore[arg-type]
            assert stored == ANSWER(data, served, kind, slug)  # type: ignore[arg-type]
    assert os.environ.get("PYTHONHASHSEED") == seed  # set for the workers only
    assert lines[0].startswith("build-all: ") and "2 workers" in lines[0]  # before any gun
    assert len(lines) == 1 + len(guns) + len(melee)


def test_a_held_lock_fails_before_any_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = _paths(tmp_path, "releases")
    paths.releases.mkdir()
    (paths.releases / ".lock").write_text("1")

    def no_work(_: Path) -> None:
        raise AssertionError("loaded data while the lock was held")

    monkeypatch.setattr(build_all, "load", no_work)
    with pytest.raises(StoreError, match="another build-all"):
        build_all.run(paths, workers=1, budget=1)


def test_build_all_recovers_a_half_swap_before_reading_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deep review 01 R3: a crash between a republish's two renames is repaired before any
    planning, so the stored builds are not lost to the triage."""
    paths = _paths(tmp_path, "releases")
    (paths.releases / ".rid.tmp.old/builds").mkdir(parents=True)
    (paths.releases / "current").write_text("rid\n")

    def stop(_: Path) -> None:
        raise KeyboardInterrupt  # past the recovery

    monkeypatch.setattr(build_all, "load", stop)
    with pytest.raises(KeyboardInterrupt):
        build_all.run(paths, workers=1, budget=1)
    folder = current(paths.releases)
    assert folder is not None and (folder / "builds").is_dir()


def test_shards_from_different_previous_releases_are_refused(tmp_path: Path) -> None:
    """Deep review 01 R4: each shard records the release it started from; shards put
    together that started from different ones are refused, not merged."""
    releases = tmp_path / "releases"
    (releases / "old").mkdir(parents=True)
    (releases / "new").mkdir()
    for i, start in enumerate((releases / "new", releases / "old")):
        part = tmp_path / f"shard{i}"
        part.mkdir()
        write = resume.keep(part, "rid", start, (i, 2), {})
        write(iter(()))
        shutil.copytree(part, releases, dirs_exist_ok=True)
    with pytest.raises(resume.MixedShards, match="0-of-2: new, 1-of-2: old"):
        resume.take(releases, "rid", releases / "new")


def test_shards_from_one_previous_release_resume(tmp_path: Path) -> None:
    releases = tmp_path / "releases"
    (releases / "new").mkdir(parents=True)
    built = WeaponBuilds(weapon="/a", slug="a", variants=[], elements=[])
    for i in range(2):
        keep = resume.keep(releases, "rid", releases / "new", (i, 2), {"a": 2.5})
        keep(iter([built] if i else []))
    assert resume.take(releases, "rid", releases / "new") == {"a": built}
    assert resume.seconds(releases, "rid") == {"a": 2.5}
    resume.clear(releases)
    for i in range(2):  # shards of another start: not reusable here
        resume.keep(releases, "rid", None, (i, 2), {})(iter([built]))
    assert resume.take(releases, "rid", releases / "new") == {}


def test_a_worker_with_other_data_fails_with_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search_pool, "_data", None)  # restored after the test
    monkeypatch.setattr(search_pool, "_error", None)
    search_pool._load(ROOT / "gamedata", "0" * 16)
    with pytest.raises(release_writer.ReleaseError, match="changed during the run"):
        search_pool._task("lenz", Search(SearchKind.MAX, None), 1)


def test_stop_kills_running_guns_at_once() -> None:
    """Ctrl+C must not wait for running guns (one can take minutes at the full budget)."""
    pool = ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"))
    job = pool.submit(time.sleep, 60)
    deadline = time.monotonic() + 10
    while not pool._processes:
        assert time.monotonic() < deadline, "worker never started"
        time.sleep(0.05)
    started = time.monotonic()
    workers.stop(pool)
    with pytest.raises(BrokenProcessPool):
        job.result(timeout=10)
    assert time.monotonic() - started < 10


def test_incremental_run_searches_only_changed_guns(paths: RefreshPaths, tmp_path: Path) -> None:
    """G90 U3: a pistol mod change re-searches the guns it fits; the rest are copied. No
    stored build uses the mod, so each is searched from its builds with it put in (G170);
    the keys equal a full run's."""
    refresh.run(paths, offline=True, fetch_images=False)
    inc = build_all.Paths(paths.gamedata, paths.reference, tmp_path / "inc", ROOT / "app", IMG)
    build_all.run(inc, workers=2, budget=1)

    upgrades = paths.raw / "de/ExportUpgrades_en.json"
    data = json.loads(upgrades.read_text())
    hornet = next(e for e in data["ExportUpgrades"] if e["uniqueName"] == HORNET)
    hornet["levelStats"][-1]["stats"] = ["+240% Damage"]
    upgrades.write_text(json.dumps(data))
    refresh.run(paths, offline=True, fetch_images=False)

    lines: list[str] = []
    summary = build_all.run(inc, workers=2, budget=1, progress=lines.append)
    searched = {line.split()[1] for line in lines[1:]}
    gamedata = load(paths.gamedata)
    mod = next(m for m in gamedata.mods.mods if m.unique_name == HORNET)
    assert searched == {w.slug for w in gamedata.weapons if fits(w, mod)}
    assert 0 < len(searched) < len(gamedata.weapons)
    copied = len(gamedata.weapons) - len(searched)
    assert f"({len(searched)} searched, 0 gated, {copied} copied)" in summary[0]
    assert (
        f"{triage.TARGETED}: {len(searched)}; copied: {copied + len(gamedata.melee)};" in lines[0]
    )

    full = build_all.Paths(paths.gamedata, paths.reference, tmp_path / "full", ROOT / "app", IMG)
    build_all.run(full, workers=2, budget=1)
    a, b = current(inc.releases), current(full.releases)
    assert a is not None and b is not None and a.name == b.name
    assert (a / INPUTS).read_bytes() == (b / INPUTS).read_bytes()
    assert (a / PARTS).read_bytes() == (b / PARTS).read_bytes()


def test_release_without_input_keys_searches_every_gun(tmp_path: Path) -> None:
    (tmp_path / "builds").mkdir()
    (tmp_path / "builds/lex-prime.json").write_text("{}")

    def sorted_(keys: dict[str, str], before: dict[str, str] | None = None) -> triage.Triage:
        return triage.triage(tmp_path, keys, before, INPUTS, "builds", True, "game data changed")

    assert sorted_({"lex-prime": "k"}).searched == {"lex-prime": "new"}  # made before U3
    (tmp_path / INPUTS).write_text('{"lex-prime": "k"}')
    assert sorted_({"lex-prime": "k"}).copied == {"lex-prime"}
    assert sorted_({"lex-prime": "other"}).searched == {"lex-prime": "game data changed"}
    assert sorted_({"lex-prime": "other"}, {"lex-prime": "k"}).gated == {"lex-prime"}


def test_every_gamedata_field_is_hashed_or_never_read() -> None:
    """Review gap: a new data file the search reads must enter the per-gun key (U3)."""
    fields = {f.name for f in dataclasses.fields(GameData)}
    assert fields == HASHED | NOT_READ
    assert not HASHED & NOT_READ


def test_every_gamedata_field_is_in_the_melee_key_or_never_read() -> None:
    fields = {f.name for f in dataclasses.fields(GameData)}
    assert fields == melee_inputs.HASHED | melee_inputs.NOT_READ
    assert not melee_inputs.HASHED & melee_inputs.NOT_READ


def test_gun_and_melee_rows_key_only_their_class(gamedata: GameData) -> None:
    """A melee weapon row rebuilds only that weapon; a gun row rebuilds no melee."""
    guns, melee = gun_keys(gamedata, "v", 1), melee_keys(gamedata, "m", 1)
    skana = next(w for w in gamedata.melee if w.name == "Skana Prime")
    changed = [
        w.model_copy(update={"range": w.range + 1}) if w is skana else w for w in gamedata.melee
    ]
    edited = dataclasses.replace(gamedata, melee=changed)
    assert gun_keys(edited, "v", 1) == guns
    after = melee_keys(edited, "m", 1)
    assert {s for s in after if after[s] != melee[s]} == {skana.slug}
    lenz = gamedata.weapons[0]
    weapons = [lenz.model_copy(update={"critical_chance": 0.9}), *gamedata.weapons[1:]]
    assert melee_keys(dataclasses.replace(gamedata, weapons=weapons), "m", 1) == melee
    assert melee_keys(gamedata, "other", 1) != melee  # the melee calculator version


def test_a_code_change_of_one_class_searches_only_that_class(tmp_path: Path) -> None:
    """Finding 4 end to end: hashed sources are a copy of `app`; an edit to a melee module
    re-searches the melee only, an edit to a gun-only module the guns only."""
    gamedata = tmp_path / "gamedata"
    frozen_data.write(FIXTURE_GAMEDATA, gamedata, ("Lex Prime",), ("Skana Prime",))
    app = tmp_path / "app"
    shutil.copytree(ROOT / "app", app, ignore=shutil.ignore_patterns("__pycache__"))
    paths = build_all.Paths(gamedata, ROOT / "reference", tmp_path / "releases", app, IMG)

    def searched() -> set[str]:
        lines: list[str] = []
        build_all.run(paths, workers=2, budget=1, progress=lines.append)
        return {line.split()[1] for line in lines[1:]}

    assert searched() == {"lex-prime", "skana-prime"}
    assert searched() == set()  # nothing changed: both copied
    first = current(paths.releases)
    with (app / "optimize/melee/slam.py").open("a") as f:
        f.write("# edit\n")
    assert searched() == {"skana-prime"}
    second = current(paths.releases)
    assert first is not None and second is not None and first != second
    assert _same_tree(first / "builds", second / "builds")
    with (app / "optimize/builds.py").open("a") as f:
        f.write("# edit\n")
    assert searched() == {"lex-prime"}
    third = current(paths.releases)
    assert third is not None and _same_tree(second / "melee", third / "melee")


def test_slowest_guns_start_first(gamedata: GameData) -> None:
    """A bonus-element gun searches every element: started last, it ran alone at the end."""
    order = slowest_first(gamedata, ["braton-prime", "soma-prime", "kuva-hind", "lenz"])
    assert order == ["kuva-hind", "braton-prime", "soma-prime", "lenz"]


def test_riven_data_is_hashed_only_with_the_flag(gamedata: GameData) -> None:
    """G95: without --rivens a riven data change rebuilds no gun; with it, every gun."""
    t = gamedata.rivens.types[0]
    changed = dataclasses.replace(
        gamedata,
        rivens=gamedata.rivens.model_copy(
            update={"types": [t.model_copy(update={"base_drain": 11}), *gamedata.rivens.types[1:]]}
        ),
    )
    off = gun_keys(gamedata, "v", 1)
    assert gun_keys(changed, "v", 1) == off
    on = gun_keys(gamedata, "v", 1, rivens=True)
    assert on != off and gun_keys(changed, "v", 1, rivens=True) != on


def test_a_riven_release_has_its_own_id() -> None:
    plain = release_writer.Key("d", "r", "c", 1)
    text = "\0".join(["d", "r", "c", "1"])
    assert plain.id == hashlib.sha256(text.encode()).hexdigest()[:16]  # ids made before G95
    assert release_writer.Key("d", "r", "c", 1, rivens=True).id != plain.id


def test_build_all_with_rivens_stores_the_advice(tmp_path: Path) -> None:
    gamedata = tmp_path / "gamedata"
    frozen_data.write(FIXTURE_GAMEDATA, gamedata, ("Lex Prime", "Hek"))
    paths = _paths(tmp_path, "releases", gamedata)
    build_all.run(paths, workers=2, budget=4, rivens=True)
    folder = current(paths.releases)
    assert folder is not None
    assert json.loads((folder / "manifest.json").read_text())["rivens"] is True
    for slug in ("lex-prime", "hek"):
        stored = json.loads((folder / "builds" / f"{slug}.json").read_text())
        assert stored["variants"][0]["riven"] is not None


def test_rows_that_cannot_apply_to_a_gun_leave_its_key_alone(gamedata: GameData) -> None:
    """Finding 4: shared tables are filtered per gun, so a melee aura row or a secondary-only
    shard buff rebuilds no primary gun."""
    before = gun_keys(gamedata, "v", 1)
    aura = gamedata.auras.auras[0].model_copy(
        update={"unique_name": "/Melee/Aura", "weapon_types": ["Sword"]}
    )
    melee = dataclasses.replace(
        gamedata, auras=gamedata.auras.model_copy(update={"auras": [*gamedata.auras.auras, aura]})
    )
    assert gun_keys(melee, "v", 1) == before
    shard, buffs = next(
        (s, b)
        for s, b in gamedata.archon_shards.buffs.items()
        if any(x.weapons == ["secondary"] for x in b)
    )
    changed = [
        b.model_copy(update={"tauforged": b.tauforged + 1}) if b.weapons == ["secondary"] else b
        for b in buffs
    ]
    shards = gamedata.archon_shards.model_copy(
        update={"buffs": {**gamedata.archon_shards.buffs, shard: changed}}
    )
    after = gun_keys(dataclasses.replace(gamedata, archon_shards=shards), "v", 1)
    category = {w.slug: w.category.value for w in gamedata.weapons}
    assert {s for s in after if after[s] != before[s]} == {
        s for s, c in category.items() if c == "secondary"
    }


def test_a_data_change_searches_from_the_stored_builds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G119: a gun whose data changed is searched, climbing first from its builds in the
    current release; the unchanged melee is copied."""
    gamedata = tmp_path / "gamedata"
    frozen_data.write(FIXTURE_GAMEDATA, gamedata, ("Lex Prime",), ("Skana Prime",))
    paths = build_all.Paths(gamedata, ROOT / "reference", tmp_path / "releases", ROOT / "app", IMG)
    build_all.run(paths, workers=2, budget=1)
    first = current(paths.releases)
    assert first is not None
    weapons = gamedata / "weapons.json"
    data = json.loads(weapons.read_text())
    rows = data if isinstance(data, list) else next(v for v in data.values() if isinstance(v, list))
    rows[0]["fire_rate"] += 0.5
    weapons.write_text(json.dumps(data))
    meta = json.loads((gamedata / "meta.json").read_text())
    files = {n: (gamedata / n).read_bytes() for n in store.DATA_FILES}
    meta["dataset_hash"] = store.dataset_hash(files)
    (gamedata / "meta.json").write_text(json.dumps(meta))
    seen: list[dict[str, search_pool.Stored]] = []
    real = search_pool.search

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["seeds"])
        return real(*args, **kwargs)

    monkeypatch.setattr(search_pool, "search", spy)
    lines: list[str] = []
    build_all.run(paths, workers=2, budget=1, progress=lines.append)
    assert {line.split()[1] for line in lines[1:]} == {"lex-prime"}
    (seeds,) = seen
    assert list(seeds) == ["lex-prime"]
    assert seeds["lex-prime"] == stored.read(first, "lex-prime")


def _drain(gamedata: Path, name: str) -> None:
    """One more drain on mod `name`, the dataset hash made again."""
    mods = json.loads((gamedata / "mods.json").read_text())
    next(m for m in mods["mods"] if m["unique_name"] == name)["base_drain"] += 1
    (gamedata / "mods.json").write_text(json.dumps(mods))
    meta = json.loads((gamedata / "meta.json").read_text())
    meta["dataset_hash"] = store.dataset_hash(
        {n: (gamedata / n).read_bytes() for n in store.DATA_FILES}
    )
    (gamedata / "meta.json").write_text(json.dumps(meta))


def test_a_change_in_mods_the_builds_do_not_use_searches_from_them_with_those_put_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G170: a mod that fits Lex Prime changed and no stored build of it uses that mod: the
    gun is searched from its builds with the mod put in. A mod a stored build uses changed:
    searched in full."""
    gamedata = tmp_path / "gamedata"
    frozen_data.write(FIXTURE_GAMEDATA, gamedata, ("Lex Prime",), ("Skana Prime",))
    paths = build_all.Paths(gamedata, ROOT / "reference", tmp_path / "releases", ROOT / "app", IMG)
    build_all.run(paths, workers=2, budget=30)
    seen: list[dict[str, frozenset[str]]] = []
    real = search_pool.search

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["targeted"])
        return real(*args, **kwargs)

    monkeypatch.setattr(search_pool, "search", spy)

    def used() -> set[str]:
        release = current(paths.releases)
        assert release is not None
        builds = gun_builds(stored.read(release, "lex-prime"))
        return {n for b in builds for n in (*b.mods, b.exilus) if n is not None}

    lex = load(gamedata).weapon_by_slug["lex-prime"]
    free = next(
        m.unique_name
        for m in load(gamedata).mods.mods
        if fits(lex, m) and m.unique_name not in used()
    )
    _drain(gamedata, free)
    lines: list[str] = []
    build_all.run(paths, workers=2, budget=30, progress=lines.append)
    assert f"{triage.TARGETED}: 1;" in lines[0]
    assert seen[-1] == {"lex-prime": frozenset({free})}

    _drain(gamedata, sorted(used())[0])
    lines.clear()
    build_all.run(paths, workers=2, budget=30, progress=lines.append)
    assert f"{triage.GAME_DATA}: 1;" in lines[0]
    assert seen[-1] == {}


def _scores(folder: Path) -> dict[tuple[str, str], float]:
    out: dict[tuple[str, str], float] = {}
    for f in sorted((folder / "builds").glob("*.json")):
        for v in json.loads(f.read_text())["variants"]:
            for kind in ("max", "recommended", "primer", "single_target", "frame"):
                if (b := v.get(kind)) and b["status"] != "what_if":
                    out[(f.stem, f"{v['element']}/{kind}")] = b["score"]
    for f in sorted((folder / "melee").glob("*.json")):
        for i, b in enumerate(json.loads(f.read_text())["builds"]):
            out[(f.stem, f"melee/{i}")] = b["score"]
    return out


def test_improve_searches_capped_builds_on_and_never_lowers_one(tmp_path: Path) -> None:
    """G120: nothing changed; `improve` searches the weapons with capped builds again from
    them with its budget, into a new release; no build scores below the one before."""
    gamedata = tmp_path / "gamedata"
    frozen_data.write(FIXTURE_GAMEDATA, gamedata, ("Lex Prime",), ("Skana Prime",))
    paths = build_all.Paths(gamedata, ROOT / "reference", tmp_path / "releases", ROOT / "app", IMG)
    build_all.run(paths, workers=2, budget=1)
    first = current(paths.releases)
    assert first is not None
    lines: list[str] = []
    summary = build_all.run(paths, workers=2, budget=1, progress=lines.append, improve=300)
    second = current(paths.releases)
    assert second is not None and second != first and first.is_dir()
    assert "improve (weapons with capped builds, searched on): 2" in lines[0]
    assert "stored builds that ended at the budget: 0" not in lines[0]
    assert "1 improved, 0 copied" in summary[0] and "improve budget 300" in summary[0]
    before, after = _scores(first), _scores(second)
    assert before.keys() == after.keys()
    assert all(after[k] >= before[k] * (1 - 1e-9) for k in before)
    assert any(after[k] > before[k] for k in before)


def test_a_stopped_run_resumes_from_the_weapons_it_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G121: a run stopped after one weapon leaves no release; the next run reuses that
    weapon, searches the other and ends equal to a run never stopped."""
    gamedata = tmp_path / "gamedata"
    frozen_data.write(FIXTURE_GAMEDATA, gamedata, ("Lex Prime",), ("Skana Prime",))
    paths = build_all.Paths(gamedata, ROOT / "reference", tmp_path / "releases", ROOT / "app", IMG)
    real: Any = search_pool.search

    def stopping(*args: Any, **kwargs: Any) -> Any:
        consume = args[5]

        def first_only(found: Any) -> Any:
            for i, b in enumerate(found):
                if i == 1:
                    raise KeyboardInterrupt
                yield b

        return real(*args[:5], lambda found: consume(first_only(found)), *args[6:], **kwargs)

    monkeypatch.setattr(search_pool, "search", stopping)
    with pytest.raises(KeyboardInterrupt):
        build_all.run(paths, workers=2, budget=1)
    assert current(paths.releases) is None
    monkeypatch.undo()
    lines: list[str] = []
    build_all.run(paths, workers=2, budget=1, progress=lines.append)
    assert "resumed (finished before the run was stopped): 1" in lines[0]
    assert len(lines) == 2  # the start line, one weapon searched
    assert not list(paths.releases.glob(".*.resume"))
    full = build_all.Paths(gamedata, ROOT / "reference", tmp_path / "full", ROOT / "app", IMG)
    build_all.run(full, workers=2, budget=1)
    a, b = current(paths.releases), current(full.releases)
    assert a is not None and b is not None and a.name == b.name
    assert _same_tree(a / "builds", b / "builds") and _same_tree(a / "melee", b / "melee")


def test_a_resume_needs_the_same_starting_release(tmp_path: Path) -> None:
    """G121: finished weapons from a run that started on another current release, or a
    file cut off mid-write, are not reused."""
    releases = tmp_path / "releases"
    (releases / ".rid.tmp/builds").mkdir(parents=True)
    (releases / ".rid.tmp/builds/cut.json").write_text('{"slug": "cu')
    assert resume.take(releases, "rid", None) == {}
    assert not (releases / ".rid.resume/builds/cut.json").exists()
    (releases / "old").mkdir()
    (releases / ".rid.resume/builds").mkdir()
    (releases / ".rid.resume/builds/x.json").write_text("{}")
    assert resume.take(releases, "rid", releases / "old") == {}
    assert not (releases / ".rid.resume/builds/x.json").exists()


def test_a_run_with_other_inputs_keeps_a_stopped_run_s_weapons(tmp_path: Path) -> None:
    """G121: a run started with another flag (another release id) does not discard what a
    stopped run finished; the stopped run's own command resumes from it."""
    releases = tmp_path / "releases"
    (releases / ".a.tmp/builds").mkdir(parents=True)
    done = releases / ".a.tmp/builds/lex-prime.json"
    done.write_text("{}")
    (releases / ".a.resume").mkdir()
    (releases / ".a.resume/previous").write_text("")
    assert resume.take(releases, "b", None) == {}
    assert (releases / ".a.resume/builds/lex-prime.json").is_file()
    resume.clear(releases)
    assert not list(releases.glob(".*.resume"))


def test_improve_also_takes_gated_weapons(tmp_path: Path) -> None:
    """G120: after a code change, `improve` searches the capped builds on instead of only
    gating them; no build scores below the one before."""
    gamedata = tmp_path / "gamedata"
    frozen_data.write(FIXTURE_GAMEDATA, gamedata, ("Lex Prime",), ("Skana Prime",))
    app = tmp_path / "app"
    shutil.copytree(ROOT / "app", app, ignore=shutil.ignore_patterns("__pycache__"))
    paths = build_all.Paths(gamedata, ROOT / "reference", tmp_path / "releases", app, IMG)
    build_all.run(paths, workers=2, budget=1)
    first = current(paths.releases)
    assert first is not None
    with (app / "optimize/builds.py").open("a") as f:
        f.write("# edit\n")
    lines: list[str] = []
    summary = build_all.run(paths, workers=2, budget=1, progress=lines.append, improve=300)
    assert (
        "improve (weapons with capped builds, searched on): 2" in lines[0]
        and " gated;" not in lines[0]
    )
    assert "0 gated, 1 improved" in summary[0]
    second = current(paths.releases)
    assert second is not None
    before, after = _scores(first), _scores(second)
    assert all(after[k] >= before[k] * (1 - 1e-9) for k in before)
    assert any(after[k] > before[k] for k in before)


def test_reseed_searches_every_gun_again_and_never_lowers_a_build(tmp_path: Path) -> None:
    """buildAll_09: nothing changed; `reseed` searches every gun again with no gate, each
    search seeded with the gun's stored builds, into a new release; melee is copied."""
    gamedata = tmp_path / "gamedata"
    frozen_data.write(FIXTURE_GAMEDATA, gamedata, ("Lex Prime",), ("Skana Prime",))
    paths = build_all.Paths(gamedata, ROOT / "reference", tmp_path / "releases", ROOT / "app", IMG)
    build_all.run(paths, workers=2, budget=1)
    first = current(paths.releases)
    assert first is not None
    lines: list[str] = []
    summary = build_all.run(paths, workers=2, budget=1, progress=lines.append, reseed=True)
    second = current(paths.releases)
    assert second is not None and second != first
    assert "reseed (guns searched again from their builds): 1" in lines[0]
    assert "1 reseeded, 0 copied), 1 melee (0 searched, 0 gated, 1 copied)" in summary[0]
    assert "reseed: " in lines[1] and "; gate:" not in summary[0]
    before, after = _scores(first), _scores(second)
    assert before.keys() == after.keys()
    assert all(after[k] >= before[k] * (1 - 1e-9) for k in before)


def test_a_reseeded_search_starts_from_its_own_build_then_the_gun_s_others(
    tmp_path: Path,
) -> None:
    gamedata = tmp_path / "gamedata"
    frozen_data.write(FIXTURE_GAMEDATA, gamedata, ("Lex Prime",), ())
    paths = build_all.Paths(gamedata, ROOT / "reference", tmp_path / "releases", ROOT / "app", IMG)
    build_all.run(paths, workers=2, budget=300)
    first = current(paths.releases)
    assert first is not None
    builds = stored.read(first, "lex-prime")
    seen = search_pool._Seen({}, {"lex-prime": builds}, {}, {}, set(), 0, {"lex-prime"}, {})
    task = Search(SearchKind.COMBAT, None, "Grineer")
    budget, kept, seeds, changed = seen.job("lex-prime", task, 20)
    own = kept_build(builds, task)
    assert (budget, kept, changed) == (20, None, frozenset())
    assert own is not None and seeds[0] == own
    assert len(seeds) > 1 and own not in seeds[1:] and len(set(map(repr, seeds))) == len(seeds)


def test_reseed_takes_copied_gated_and_searched_guns_with_stored_builds(tmp_path: Path) -> None:
    (tmp_path / "builds").mkdir()
    for s in ("kept", "gated", "changed"):
        (tmp_path / "builds" / f"{s}.json").write_text("{}")
    guns = triage.Triage({"kept"}, {"gated"}, {"changed": "game data changed", "new": "new"})
    stored.to_reseed(tmp_path, guns)
    assert guns.reseeded == {"kept", "gated", "changed"}
    assert (guns.copied, guns.gated, guns.searched) == (set(), set(), {"new": "new"})

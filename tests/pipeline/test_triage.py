"""G108 end to end: build-all after a calculator code change, on a tiny world (Lex Prime and
Skana Prime, 20 mods, Corpus and Grineer) so full searches end below the budget."""

import json
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.api.app import IMG
from app.gamedata import store
from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee.builds import MeleeWeaponBuilds
from app.gamedata.release import current
from app.pipeline import build_all, frozen_data

ROOT = Path(__file__).resolve().parents[2]
BUDGET = 20_000
KEEP = {
    *("Hornet Strike", "Barrel Diffusion", "Lethal Torrent", "Pistol Gambit", "Target Cracker"),
    *("Heated Charge", "Deep Freeze", "Convulsion", "Pathogen Rounds", "Expel Grineer"),
    *("Pressure Point", "Organ Shatter", "Fury", "Blood Rush", "Condition Overload"),
    *("Molten Impact", "North Wind", "Fever Strike", "Voltaic Strike", "Smite Grineer"),
}
COMBAT = "        return combat_score(c.score), tie(c)\n"  # combat ranking of guns and melee
RANKING = "optimize/scoring/driver.py"
SCORED = "            return objective(lo if times is None else replace(lo, kill_times=times))\n"
OWN = "        own = schedule(build_loadout(data, weapon, regular, exilus, picks, bonus))[0]\n"


def _world(root: Path) -> None:
    gamedata = root / "gamedata"
    frozen_data.write(ROOT / "tests/fixtures/gamedata", gamedata, ("Lex Prime",), ("Skana Prime",))
    mods = json.loads((gamedata / "mods.json").read_text())
    mods["mods"] = [m for m in mods["mods"] if m["name"] in KEEP]
    (gamedata / "mods.json").write_text(json.dumps(mods))
    enemies = json.loads((gamedata / "enemies.json").read_text())
    two = [e for e in enemies if e["faction"] in ("Corpus", "Grineer")]
    (gamedata / "enemies.json").write_text(json.dumps(two))
    meta = json.loads((gamedata / "meta.json").read_text())
    meta["dataset_hash"] = store.dataset_hash(
        {n: (gamedata / n).read_bytes() for n in store.DATA_FILES}
    )
    (gamedata / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    shutil.copytree(ROOT / "app", root / "app", ignore=shutil.ignore_patterns("__pycache__"))


def _paths(root: Path, releases: str = "releases") -> build_all.Paths:
    return build_all.Paths(
        root / "gamedata", ROOT / "reference", root / releases, root / "app", IMG
    )


def _run(paths: build_all.Paths, budget: int = BUDGET) -> tuple[list[str], list[str]]:
    lines: list[str] = []
    summary = build_all.run(paths, workers=2, budget=budget, progress=lines.append)
    return lines, summary


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The tiny world with one full release."""
    root = tmp_path_factory.mktemp("world")
    _world(root)
    _run(_paths(root))
    return root


@pytest.fixture
def world(built: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the built world; spawned workers import its `app` (they take this
    process's `sys.path`), so an edit there changes what they compute."""
    shutil.copytree(built, tmp_path / "w", symlinks=True)
    monkeypatch.syspath_prepend(str(tmp_path / "w"))
    return tmp_path / "w"


def _comment(root: Path, module: str) -> None:
    with (root / "app" / module).open("a") as f:
        f.write("# edit\n")


def _edit(root: Path, module: str, old: str, new: str) -> None:
    path = root / "app" / module
    text = path.read_text()
    assert text.count(old) == 1, f"{module}: {old!r} not found once"
    path.write_text(text.replace(old, new))


def _release(root: Path, releases: str = "releases") -> Path:
    folder = current(root / releases)
    assert folder is not None
    return folder


def _files(folder: Path) -> dict[str, bytes]:
    return {
        f"{kind}/{p.name}": p.read_bytes()
        for kind in ("builds", "melee")
        for p in sorted((folder / kind).glob("*.json"))
    }


def _scores(folder: Path) -> dict[tuple[str, ...], float]:
    """Every searched build's score, by weapon and build."""
    out: dict[tuple[str, ...], float] = {}
    for p in (folder / "builds").glob("*.json"):
        gun = WeaponBuilds.model_validate_json(p.read_bytes())
        for v in gun.variants:
            named = {"max": v.max, "rec": v.recommended, "primer": v.primer}
            named |= {"single": v.single_target, "frame": v.frame, **v.factions}
            for name, b in named.items():
                if b is not None:
                    out[(gun.slug, str(v.element), name)] = b.score
    for p in (folder / "melee").glob("*.json"):
        melee = MeleeWeaponBuilds.model_validate_json(p.read_bytes())
        for m in melee.builds:
            key = (m.mode, str(m.faction), str(m.single_target), str(m.element))
            out[(melee.slug, *key)] = m.score
    return out


def _gate_lines(lines: list[str]) -> Iterator[tuple[str, str]]:
    for line in lines[1:]:
        slug, rest = line.split()[1], line.split(" gate: ", 1)
        yield slug, rest[1].split(",")[0] if len(rest) == 2 else "searched"


def test_unchanged_code_copies_every_weapon(world: Path) -> None:
    before = _files(_release(world))
    lines, summary = _run(_paths(world))
    assert len(lines) == 1 and "copied: 2" in lines[0] and " gated;" not in lines[0]
    assert "(0 searched, 0 gated, 1 copied)" in summary[0]
    assert _files(_release(world)) == before


def test_a_code_only_change_copies_builds_that_stay_optimal(world: Path) -> None:
    """A comment in a module both classes import: every weapon gated, none searched, every
    build file byte-identical; budget_capped counted on the start line."""
    before = _files(_release(world))
    _comment(world, "optimize/fight/combat.py")
    lines, summary = _run(_paths(world))
    assert "calculator code changed (guns and melee): 2 gated" in lines[0]
    assert "stored builds that ended at the budget: 0;" in lines[0]
    assert dict(_gate_lines(lines)) == {"lex-prime": "unchanged", "skana-prime": "unchanged"}
    assert all(" 0 searched, " in line for line in lines[1:])
    assert "gate: 2 unchanged" in summary[0]
    assert _files(_release(world)) == before


def test_two_gated_runs_are_byte_identical(world: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    shutil.copytree(world, other, symlinks=True)
    for root in (world, other):  # the workers run `world`'s code for both
        _edit(root, RANKING, COMBAT, "        return 2 * combat_score(c.score), tie(c)\n")
        _run(_paths(root))
    assert _files(_release(world)) == _files(_release(other))


def test_a_score_change_keeps_the_builds_and_equals_a_full_run(world: Path) -> None:
    """Every combat score doubles, no best build moves: the loadouts are kept and their
    numbers rewritten, exactly as a fresh full run of the new code writes them."""
    _edit(world, RANKING, COMBAT, "        return 2 * combat_score(c.score), tie(c)\n")
    lines, _ = _run(_paths(world))
    assert dict(_gate_lines(lines)) == {"lex-prime": "updated", "skana-prime": "updated"}
    _run(_paths(world, "fresh"))
    assert _files(_release(world)) == _files(_release(world, "fresh"))


def test_a_probe_that_beats_a_build_searches_it_again(world: Path) -> None:
    """Hornet Strike, in every stored gun build, now cuts the score (and the stored-build floor)
    to a tenth: the gun is searched
    again from its old builds; each build is at least as good as a fresh full run's."""
    halved = (
        "            value, tie = objective("
        "lo if times is None else replace(lo, kill_times=times))\n"
        '            hit = any(m.name == "Hornet Strike" for m in regular)\n'
        "            return value * (0.1 if hit else 1), tie\n"
    )
    _edit(world, "optimize/scoring/searches.py", SCORED, halved)
    floored = (
        "        own = schedule(build_loadout(data, weapon, regular, exilus, picks, bonus))[0]\n"
        '        if any(m.name == "Hornet Strike" for m in regular):\n'
        "            own = (own[0] * 0.1, own[1])\n"
    )
    _edit(world, "optimize/scoring/searches.py", OWN, floored)
    lines, _ = _run(_paths(world))
    assert dict(_gate_lines(lines)) == {"lex-prime": "searched again", "skana-prime": "unchanged"}
    _run(_paths(world, "fresh"))
    gated, fresh = _scores(_release(world)), _scores(_release(world, "fresh"))
    assert gated.keys() == fresh.keys()
    assert all(gated[k] >= fresh[k] for k in fresh)
    hornet = "/Lotus/Upgrades/Mods/Pistol/WeaponDamageAmountMod"
    stored = WeaponBuilds.model_validate_json(
        (_release(world) / "builds/lex-prime.json").read_bytes()
    )
    assert hornet not in stored.variants[0].recommended.mods


def test_a_tie_after_rounding_copies(world: Path) -> None:
    """A change below the search's rounding (a reordered float sum) re-searches nothing."""
    before = _files(_release(world))
    _edit(
        world,
        RANKING,
        COMBAT,
        "        return combat_score(c.score) * (1 + 1e-13), tie(c)\n",
    )
    lines, _ = _run(_paths(world))
    assert dict(_gate_lines(lines)) == {"lex-prime": "unchanged", "skana-prime": "unchanged"}
    assert _files(_release(world)) == before


class _Started(Exception):
    pass


def _start_line(paths: build_all.Paths, budget: int = BUDGET) -> str:
    """build-all's first line; the run is stopped there."""

    def stop(line: str) -> None:
        raise _Started(line)

    with pytest.raises(_Started) as started:
        build_all.run(paths, workers=2, budget=budget, progress=stop)
    return str(started.value)


def test_a_search_or_budget_change_searches_every_weapon(world: Path) -> None:
    _comment(world, "optimize/search/climb.py")
    line = _start_line(_paths(world))
    assert "search code changed: 2;" in line and " gated;" not in line
    shutil.rmtree(world / "app")
    shutil.copytree(ROOT / "app", world / "app", ignore=shutil.ignore_patterns("__pycache__"))
    line = _start_line(_paths(world), BUDGET - 1)
    assert "budget changed: 2;" in line and " gated;" not in line


def test_a_release_without_search_version_gates_a_search_change(world: Path) -> None:
    """Releases made before G108 have no `search_version`: their weapons are gated."""
    manifest = _release(world) / "manifest.json"
    found = json.loads(manifest.read_text())
    del found["search_version"]
    manifest.write_text(json.dumps(found))
    _comment(world, "optimize/search/climb.py")
    line = _start_line(_paths(world))
    assert "2 gated;" in line and "search code changed" not in line


def test_budget_capped_builds_are_counted(world: Path) -> None:
    """At a budget of 300 every search ends at the budget, so every stored build says so;
    the next run's start line counts them."""
    _run(_paths(world, "small"), 300)
    stored = _scores(_release(world, "small"))
    gun = WeaponBuilds.model_validate_json(
        (_release(world, "small") / "builds/lex-prime.json").read_bytes()
    )
    assert gun.variants[0].recommended.budget_capped
    melee = MeleeWeaponBuilds.model_validate_json(
        (_release(world, "small") / "melee/skana-prime.json").read_bytes()
    )
    assert all(b.budget_capped for b in melee.builds)
    builds = len(stored)
    assert f"stored builds that ended at the budget: {builds};" in _start_line(
        _paths(world, "small"), 300
    )

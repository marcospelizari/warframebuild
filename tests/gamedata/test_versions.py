import shutil
from pathlib import Path

import pytest

from app.gamedata import versions


def test_every_version_entry_names_a_module() -> None:
    """A renamed or mistyped entry would hash only package `__init__` files: the version
    would stop following the code, and nothing else reports it."""
    for entry in versions.ENTRIES:
        assert versions.calculator_version(versions.APP, entry)


def test_an_entry_that_names_no_module_fails() -> None:
    with pytest.raises(ValueError, match="not a module"):
        versions.calculator_version(versions.APP, "app.optimize.melee.buildz")


def test_calculator_version_follows_what_the_gun_search_imports(tmp_path: Path) -> None:
    """Finding 4: only modules the entry point imports, directly or not, are hashed; a module
    it never imports (melee mechanics, the API) leaves the version unchanged."""
    files = {
        "__init__.py": "",
        "optimize/__init__.py": "",
        "optimize/builds.py": "from app.optimize import scoring\nfrom app.domain.hit import f\n",
        "optimize/scoring.py": "import app.gamedata.models\n",
        "optimize/melee.py": "a = 1\n",
        "domain/__init__.py": "",
        "domain/hit.py": "def f(): pass\n",
        "gamedata/__init__.py": "",
        "gamedata/models.py": "a = 1\n",
        "api/x.py": "a = 1\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    before = versions.calculator_version(tmp_path)
    for unrelated in ("optimize/melee.py", "api/x.py"):
        (tmp_path / unrelated).write_text("a = 2\n")
        assert versions.calculator_version(tmp_path) == before, unrelated
    for imported in ("domain/hit.py", "gamedata/models.py", "domain/__init__.py"):
        (tmp_path / imported).write_text("b = 3\n")
        after = versions.calculator_version(tmp_path)
        assert after != before, imported
        before = after


def test_the_real_gun_search_closure_leaves_out_api_and_pipeline() -> None:
    closure = {
        p.relative_to(versions.APP).parts[0]
        for p in versions._closure(versions.APP, versions.GUN_SEARCH)
    }
    assert {"optimize", "domain", "gamedata"} <= closure
    assert not closure & {"api", "pipeline", "parse", "cli"}


def test_melee_mechanics_stay_outside_the_gun_search_closure() -> None:
    closure = versions._closure(versions.APP, versions.GUN_SEARCH)
    names = ("loadout.py", "combat.py", "slam.py", "throw.py", "builds.py")
    melee = {versions.APP / "optimize" / "melee" / f for f in names}
    assert all(p.exists() for p in melee)
    assert not closure & melee


def test_the_melee_search_entry_reaches_every_melee_mechanic() -> None:
    """The melee entry point's closure holds the melee modules, so they key melee builds."""
    closure = versions._closure(versions.APP, versions.MELEE_SEARCH)
    melee = versions.APP / "optimize" / "melee"
    names = ("builds.py", "loadout.py", "combat.py", "slam.py", "throw.py")
    assert {melee / f for f in names} <= closure
    layers = {p.relative_to(versions.APP).parts[0] for p in closure}
    assert not layers & {"api", "pipeline", "parse", "cli"}


def test_gun_and_melee_versions_change_apart(tmp_path: Path) -> None:
    """Finding 4: a melee-only module edit keeps the gun version and the reverse."""
    app = tmp_path / "app"
    shutil.copytree(versions.APP, app, ignore=shutil.ignore_patterns("__pycache__"))
    melee = versions.MELEE_SEARCH

    def both() -> tuple[str, str]:
        return (
            versions.calculator_version(app),
            versions.calculator_version(app, melee),
        )

    gun, mel = both()
    with (app / "optimize/melee/throw.py").open("a") as f:
        f.write("# edit\n")
    assert both()[0] == gun and both()[1] != mel
    gun, mel = both()
    with (app / "optimize/stored_build.py").open("a") as f:
        f.write("# edit\n")
    assert both()[0] != gun and both()[1] == mel
    gun, mel = both()
    search = versions.search_version(app)  # G108: unchanged by the edits above
    with (app / "optimize/search/climb.py").open("a") as f:  # shared by both searches
        f.write("# edit\n")
    assert both()[0] != gun and both()[1] != mel
    assert versions.search_version(app) != search

"""A small release shared by the API tests."""

import shutil
from pathlib import Path

import pytest

from app.gamedata import release as gamedata_release
from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee_builds import MeleeWeaponBuilds
from app.gamedata.store import GameData
from app.optimize import melee_builds
from app.pipeline import release
from tests.conftest import Built

ROOT = Path(__file__).resolve().parents[2]
GUNS = ("Soma Prime", "Kuva Hind")


@pytest.fixture(scope="session")
def releases(tmp_path_factory: pytest.TempPathFactory, gamedata: GameData, built: Built) -> Path:
    """A release holding only GUNS, at a small budget."""
    folder = tmp_path_factory.mktemp("releases")
    weapons = [w for w in gamedata.weapons if w.name in GUNS]
    calculator = gamedata_release.calculator_version(gamedata_release.APP)
    key = release.Key(gamedata.meta.dataset_hash, "ref", calculator, 20)
    stored = [built(w.name, 20) for w in weapons]
    slugs = {w.slug for w in weapons}
    release.publish(folder, key, ROOT / "gamedata", ROOT / "reference", stored, slugs)
    return folder


@pytest.fixture
def soma_primer(tmp_path: Path, releases: Path) -> Path:
    """A copy of `releases` where Soma Prime is the only good primer (G49)."""
    copy = tmp_path / "primer-releases"
    shutil.copytree(releases, copy)
    folder = gamedata_release.current(copy)
    assert folder is not None
    (folder / "primers.json").write_text('{"good": ["soma-prime"]}')
    return copy


MELEE = ("Skana Prime", "Tenet Exec", "Glaive Prime")  # normal; normal + slam; throw


@pytest.fixture(scope="session")
def melee_releases(
    tmp_path_factory: pytest.TempPathFactory, gamedata: GameData, built: Built
) -> Path:
    """A release holding GUNS and MELEE, at a small budget, melee built by this code."""
    folder = tmp_path_factory.mktemp("melee-releases")
    guns = [w for w in gamedata.weapons if w.name in GUNS]
    melee = [w for w in gamedata.melee if w.name in MELEE]
    app = gamedata_release.APP
    key = release.Key(
        gamedata.meta.dataset_hash,
        "ref",
        gamedata_release.calculator_version(app),
        20,
        melee=gamedata_release.calculator_version(app, gamedata_release.MELEE_SEARCH),
    )
    stored: list[WeaponBuilds | MeleeWeaponBuilds] = [built(w.name, 20) for w in guns]
    stored += [melee_builds.stored(melee_builds.weapon_builds(gamedata, w, 20)) for w in melee]
    slugs = {w.slug for w in guns}
    release.publish(
        folder,
        key,
        ROOT / "gamedata",
        ROOT / "reference",
        stored,
        slugs,
        melee={w.slug for w in melee},
    )
    return folder

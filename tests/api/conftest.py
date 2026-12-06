"""A small release shared by the API tests."""

import gzip
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from app.gamedata import release as gamedata_release
from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee.builds import MeleeWeaponBuilds
from app.gamedata.release import AnswerKind, Release
from app.gamedata.store import GameData, load
from app.optimize.melee import builds as melee_builds
from app.pipeline import release_writer
from tests.conftest import ANSWER, Built, running_key

ROOT = Path(__file__).resolve().parents[2]
GUNS = ("Soma Prime", "Kuva Hind")


@pytest.fixture(scope="session")
def releases(tmp_path_factory: pytest.TempPathFactory, gamedata: GameData, built: Built) -> Path:
    """A release holding only GUNS, at a small budget."""
    folder = tmp_path_factory.mktemp("releases")
    weapons = [w for w in gamedata.weapons if w.name in GUNS]
    key = running_key(gamedata.meta.dataset_hash, 20)
    stored = [built(w.name, 20) for w in weapons]
    slugs = {w.slug for w in weapons}
    release_writer.publish(
        folder, key, ROOT / "gamedata", ROOT / "reference", stored, slugs, answer=ANSWER
    )
    return folder


@pytest.fixture
def soma_primer(tmp_path: Path, releases: Path) -> Path:
    """A copy of `releases` where Soma Prime is the only good primer (G49)."""
    copy = tmp_path / "primer-releases"
    shutil.copytree(releases, copy)
    folder = gamedata_release.current(copy)
    assert folder is not None
    (folder / "primers.json").write_text('{"good": ["soma-prime"]}')
    served = gamedata_release.open_current(copy)
    assert served is not None
    data = load(served.gamedata)
    for slug in ("soma-prime", "kuva-hind"):  # the answers build-all makes with these primers
        body = ANSWER(data, served, AnswerKind.GUNS, slug)
        gamedata_release.answer_path(folder, AnswerKind.GUNS, slug).write_bytes(gzip.compress(body))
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
    key = running_key(gamedata.meta.dataset_hash, 20, melee=True)
    stored: list[WeaponBuilds | MeleeWeaponBuilds] = [built(w.name, 20) for w in guns]
    stored += [melee_builds.stored(melee_builds.weapon_builds(gamedata, w, 20)) for w in melee]
    slugs = {w.slug for w in guns}
    release_writer.publish(
        folder,
        key,
        ROOT / "gamedata",
        ROOT / "reference",
        stored,
        slugs,
        melee={w.slug for w in melee},
        answer=ANSWER,
    )
    return folder


@dataclass(frozen=True)
class Pre100(Release):
    """A release as made before G100: no Single-target builds."""

    def builds(self, slug: str) -> WeaponBuilds:
        b = super().builds(slug)
        variants = [v.model_copy(update={"single_target": None}) for v in b.variants]
        return b.model_copy(update={"variants": variants})

    def melee_builds(self, slug: str) -> MeleeWeaponBuilds:
        b = super().melee_builds(slug)
        return b.model_copy(update={"builds": [x for x in b.builds if not x.single_target]})

    @classmethod
    def of(cls, release: Release) -> "Pre100":
        return cls(release.folder, release.id, release.dataset_hash, release.melee)

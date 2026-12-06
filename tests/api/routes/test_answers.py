"""G101 R6: /builds serves the answer `wfb build-all` stored, the same bytes the old
request-time path made, and never computes one."""

import gzip
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.answers.builds_response import expand
from app.answers.melee_response import expand as expand_melee
from app.api.app import IMG, create_app
from app.api.rate_limit import RateLimit
from app.gamedata.release import AnswerKind, answer_path, current, open_current
from app.gamedata.store import GameData, load
from tests.api.conftest import GUNS, MELEE


def _client(tmp_path: Path, gamedata: GameData, releases: Path) -> TestClient:
    app = create_app(web_dist=tmp_path / "missing", data=gamedata, releases=releases)
    app.state.rate_limit = RateLimit(rate=1e9, burst=10**9)
    return TestClient(app)


def test_stored_answers_equal_the_request_time_path(
    tmp_path: Path, gamedata: GameData, melee_releases: Path
) -> None:
    release = open_current(melee_releases)
    assert release is not None and release.melee
    data = load(release.gamedata)
    client = _client(tmp_path, gamedata, melee_releases)
    guns = [w.slug for w in gamedata.weapons if w.name in GUNS]
    melee = [w.slug for w in gamedata.melee if w.name in MELEE]
    assert len(guns) == len(GUNS) and len(melee) == len(MELEE)
    for slug in guns:
        old = expand(data, release, slug)
        assert gzip.decompress(release.answer(AnswerKind.GUNS, slug)) == old
        assert client.get(f"/api/weapons/{slug}/builds").content == old
    for slug in melee:
        old = expand_melee(data, release, slug, IMG)
        assert gzip.decompress(release.answer(AnswerKind.MELEE, slug)) == old
        assert client.get(f"/api/melee/{slug}/builds").content == old


def test_gzip_clients_get_the_stored_bytes(
    tmp_path: Path, gamedata: GameData, releases: Path
) -> None:
    folder = current(releases)
    assert folder is not None
    stored = answer_path(folder, AnswerKind.GUNS, "soma-prime").read_bytes()
    response = _client(tmp_path, gamedata, releases).get(
        "/api/weapons/soma-prime/builds", headers={"Accept-Encoding": "gzip"}
    )
    assert response.headers["content-encoding"] == "gzip"
    assert response.headers["vary"] == "Accept-Encoding"
    assert gzip.decompress(stored) == response.content  # the client decoded it once


@pytest.mark.parametrize(
    ("path", "kind", "slug"),
    [
        ("/api/weapons/soma-prime/builds", "guns", "soma-prime"),
        ("/api/melee/skana-prime/builds", "melee", "skana-prime"),
    ],
)
def test_a_missing_answer_is_an_error_not_a_compute(
    tmp_path: Path, gamedata: GameData, melee_releases: Path, path: str, kind: str, slug: str
) -> None:
    copy = tmp_path / "releases"
    shutil.copytree(melee_releases, copy)
    folder = current(copy)
    assert folder is not None
    answer_path(folder, kind, slug).unlink()  # type: ignore[arg-type]
    response = _client(tmp_path, gamedata, copy).get(path)
    assert (response.status_code, response.json()["code"]) == (503, "release_gone")


def test_answers_of_other_answer_code_are_not_served(tmp_path: Path, releases: Path) -> None:
    """E10 for stored answers: an API code change needs a new build-all."""
    copy = tmp_path / "releases"
    shutil.copytree(releases, copy)
    folder = current(copy)
    assert folder is not None
    manifest = folder / "manifest.json"
    manifest.write_text(
        manifest.read_text().replace('"answers_version": "', '"answers_version": "x')
    )
    with TestClient(create_app(web_dist=tmp_path, releases=copy)) as client:
        response = client.get("/api/weapons/soma-prime/builds")
        assert (response.status_code, response.json()["code"]) == (503, "no_release")

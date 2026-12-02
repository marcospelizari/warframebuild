import asyncio
import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.answers.assumptions import incarnon_melee
from app.api.app import create_app
from app.api.rate_limit import RateLimit
from app.api.routes import melee
from app.gamedata import release as gamedata_release
from app.gamedata.store import GameData
from app.optimize.melee_incarnon import chosen
from tests.api.conftest import GUNS, MELEE

INDEX = """<!doctype html><html><head>
<!-- page-meta --><title>warframeBuild</title><!-- /page-meta -->
</head><body><div id="root"></div></body></html>"""


def _client(tmp_path: Path, gamedata: GameData, releases: Path) -> TestClient:
    """The app on `releases`; its data holds only the release's guns and melee weapons."""
    data = replace(
        gamedata,
        weapons=[w for w in gamedata.weapons if w.name in GUNS],
        melee=[w for w in gamedata.melee if w.name in MELEE],
    )
    (tmp_path / "web").mkdir(exist_ok=True)
    (tmp_path / "web/index.html").write_text(INDEX)
    app = create_app(web_dist=tmp_path / "web", data=data, releases=releases)
    app.state.rate_limit = RateLimit(rate=1e9, burst=10**9)
    return TestClient(app)


@pytest.fixture
def client(tmp_path: Path, gamedata: GameData, melee_releases: Path) -> TestClient:
    return _client(tmp_path, gamedata, melee_releases)


@pytest.fixture
def stale(tmp_path: Path, gamedata: GameData, melee_releases: Path) -> TestClient:
    """The same release, its melee builds made by other melee calculator code."""
    copy = tmp_path / "stale-releases"
    shutil.copytree(melee_releases, copy)
    folder = gamedata_release.current(copy)
    assert folder is not None
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["melee_calculator_version"] = "other"
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return _client(tmp_path, gamedata, copy)


def test_melee_list_names_class_modes_and_kind(client: TestClient) -> None:
    body = client.get("/api/melee").json()
    rows = {w["slug"]: w for w in body["weapons"]}
    assert sorted(rows) == ["glaive-prime", "skana-prime", "tenet-exec"]
    assert rows["glaive-prime"]["weapon_type"] == "Glaive"
    assert rows["glaive-prime"]["modes"] == ["throw"]
    assert rows["tenet-exec"]["modes"] == ["normal", "slam"]
    assert rows["tenet-exec"]["progenitor"] is True
    assert rows["skana-prime"]["modes"] == ["normal"]
    assert body["level"] == 120


def test_builds_per_mode_recommended_and_factions(client: TestClient) -> None:
    response = client.get("/api/melee/tenet-exec/builds")
    assert response.status_code == 200
    body = response.json()
    assert body["weapon"] == {
        "slug": "tenet-exec",
        "name": "Tenet Exec",
        "weapon_type": "Heavy Blade",
    }
    assert [m["mode"] for m in body["modes"]] == ["normal", "slam"]
    for mode in body["modes"]:
        assert mode["recommended"]["faction"] is None
        assert len(mode["factions"]) == 8
        assert all(b["faction"] == f for f, b in mode["factions"].items())
    slam = body["modes"][1]["recommended"]
    assert slam["crowd"]["reach"] is None and slam["crowd"]["radius"] > 0
    assert slam["bonus_element"] is not None  # Tenet bonus element
    assert len(slam["slots"]) == 8


def test_rescored_build_agrees_with_its_stored_score(client: TestClient) -> None:
    """kill time = single-target average kill / crowd share = 1 / stored score (E8)."""
    for slug in ("skana-prime", "glaive-prime"):
        for mode in client.get(f"/api/melee/{slug}/builds").json()["modes"]:
            for b in [mode["recommended"], *mode["factions"].values()]:
                assert b["kill_time"] == pytest.approx(1 / b["score"])
                single = b["combat"]["score"]
                assert single / b["crowd"]["share"] == pytest.approx(b["kill_time"], rel=1e-4)


def test_builds_carry_the_cards_of_their_mods_and_arcanes(client: TestClient) -> None:
    body = client.get("/api/melee/skana-prime/builds").json()
    cards = {m["unique_name"] for m in body["mods"]}
    arcanes = {a["unique_name"] for a in body["arcanes"]}
    for mode in body["modes"]:
        for b in [mode["recommended"], *mode["factions"].values()]:
            assert {s["mod"] for s in b["slots"] if s["mod"]} <= cards
            if b["arcane"]:
                assert b["arcane"]["unique_name"] in arcanes
    normal = body["modes"][0]["recommended"]
    assert normal["crowd"]["reach"] > 0 and normal["crowd"]["enemies"] >= 1


def test_builds_answer_304_on_a_matching_etag(client: TestClient) -> None:
    first = client.get("/api/melee/glaive-prime/builds")
    again = client.get(
        "/api/melee/glaive-prime/builds", headers={"If-None-Match": first.headers["etag"]}
    )
    assert again.status_code == 304


@pytest.mark.parametrize("slug", ["soma-prime", "nope", "..manifest"])
def test_only_melee_slugs_have_melee_builds(client: TestClient, slug: str) -> None:
    response = client.get(f"/api/melee/{slug}/builds")
    assert (response.status_code, response.json()["code"]) == (404, "unknown_weapon")


def test_melee_tiers_one_row_per_weapon_by_its_best_mode(client: TestClient) -> None:
    body = client.get("/api/melee/tiers").json()
    assert [t["name"] for t in body["tiers"]] == ["S", "A", "B", "C", "D", "E", "F"]
    rows = [r for t in body["tiers"] for r in t["weapons"]]
    assert sorted(r["slug"] for r in rows) == ["glaive-prime", "skana-prime", "tenet-exec"]
    assert rows[0]["kill_time"] == body["fastest"]
    assert [r["kill_time"] for r in rows] == sorted(r["kill_time"] for r in rows)
    exec_ = next(r for r in rows if r["slug"] == "tenet-exec")
    modes = client.get("/api/melee/tenet-exec/builds").json()["modes"]
    best = max(modes, key=lambda m: m["recommended"]["score"])
    assert exec_["mode"] == best["mode"]
    assert exec_["kill_time"] == pytest.approx(best["recommended"]["kill_time"])
    assert next(r for r in rows if r["slug"] == "glaive-prime")["mode"] == "throw"


def test_stale_melee_says_rebuilding_while_guns_are_served(stale: TestClient) -> None:
    for path in ("/api/melee/skana-prime/builds", "/api/melee/tiers"):
        response = stale.get(path)
        assert (response.status_code, response.json()["code"]) == (503, "melee_rebuilding")
    assert stale.get("/api/melee").status_code == 200  # names and pictures still listed
    assert stale.get("/api/weapons/soma-prime/builds").status_code == 200
    assert stale.get("/api/tiers/primary").status_code == 200
    page = stale.get("/w/skana-prime")  # the page still opens, without a build summary
    assert page.status_code == 200
    assert "<title>Skana Prime build: mods, forma, arcane | warframeBuild</title>" in page.text


def test_no_release_answers_503(tmp_path: Path, gamedata: GameData) -> None:
    client = TestClient(create_app(web_dist=tmp_path, data=gamedata, releases=tmp_path))
    response = client.get("/api/melee/tiers")
    assert (response.status_code, response.json()["code"]) == (503, "no_release")


def test_sitemap_lists_melee_pages_and_tier_list(client: TestClient) -> None:
    body = client.get("/sitemap.xml").text
    for path in ("/tier-list/melee", "/w/skana-prime", "/w/glaive-prime", "/w/soma-prime"):
        assert f"<loc>http://testserver{path}</loc>" in body


def test_melee_pages_carry_their_meta_tags(client: TestClient) -> None:
    page = client.get("/w/glaive-prime").text
    assert "<title>Glaive Prime build: mods, forma, arcane | warframeBuild</title>" in page
    assert 'name="description" content="Recommended Glaive Prime build: ' in page
    faction = client.get("/w/glaive-prime/the-murmur").text
    assert "<title>Glaive Prime build against The Murmur | warframeBuild</title>" in faction
    assert client.get("/w/glaive-prime/primer").status_code == 404  # no Primer on melee
    single = client.get("/w/glaive-prime/single-target").text
    assert "<title>Glaive Prime single-target build | warframeBuild</title>" in single
    tiers = client.get("/tier-list/melee")
    assert tiers.status_code == 200
    assert "<title>Melee tier list | warframeBuild</title>" in tiers.text


def test_melee_icons_are_served_by_slug(tmp_path: Path, gamedata: GameData) -> None:
    (tmp_path / "img/weapons").mkdir(parents=True)
    (tmp_path / "img/weapons/skana-prime.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    app = create_app(web_dist=tmp_path / "missing", data=gamedata, img_dir=tmp_path / "img")
    client = TestClient(app)
    assert client.get("/img/weapons/skana-prime.png").status_code == 200
    listed = {w["slug"]: w["image"] for w in client.get("/api/melee").json()["weapons"]}
    assert listed["skana-prime"] == "/img/weapons/skana-prime.png"


def test_single_target_build_per_mode(client: TestClient) -> None:
    """G100: every mode has a Single-target build, re-scored without Galvanized stacks."""
    for slug in ("skana-prime", "tenet-exec", "glaive-prime"):
        for mode in client.get(f"/api/melee/{slug}/builds").json()["modes"]:
            single = mode["single_target"]
            assert single["faction"] is None and single["mode"] == mode["mode"]
            assert single["kill_time"] == pytest.approx(1 / single["score"])
            share = single["crowd"]["share"]
            assert single["combat"]["score"] / share == pytest.approx(single["kill_time"], rel=1e-4)
            rec, st = mode["recommended"], single
            same = sorted(map(str, rec["slots"])) == sorted(map(str, st["slots"])) and (
                rec["exilus"],
                rec["arcane"],
            ) == (st["exilus"], st["arcane"])
            assert mode["single_target_same"] == same
        assert len(mode["factions"]) == 8


def test_melee_single_target_tier_list(client: TestClient) -> None:
    body = client.get("/api/melee/tiers?build=single_target").json()
    assert body["build"] == "single_target"
    rows = {r["slug"]: r for t in body["tiers"] for r in t["weapons"]}
    modes = client.get("/api/melee/skana-prime/builds").json()["modes"]
    best = max(modes, key=lambda m: m["single_target"]["score"])
    assert rows["skana-prime"]["kill_time"] == pytest.approx(best["single_target"]["kill_time"])


def test_incarnon_builds_state_the_form_and_list_their_evolutions(client: TestClient) -> None:
    """G99: always in Incarnon Form, stated; the chosen perks are the weapon's, one per tier."""
    body = client.get("/api/melee/skana-prime/builds").json()
    for mode in body["modes"]:
        for b in [mode["recommended"], *mode["factions"].values()]:
            ids = [a["id"] for a in b["assumptions"]]
            assert "incarnon_form" in ids and "incarnon_mechanic" in ids
            tiers = [p["tier"] for p in b["perks"]]
            assert tiers == sorted(set(tiers)) and len(tiers) <= 3
    glaive = client.get("/api/melee/glaive-prime/builds").json()["modes"][0]["recommended"]
    assert glaive["assumptions"] == [] and glaive["perks"] == []


def test_obex_page_states_its_finisher_loop_and_abilities(gamedata: GameData) -> None:
    """G99 Q5: Obex is strong with finisher abilities, not counted (stated)."""
    obex = next(w for w in gamedata.melee if w.name == "Prisma Obex")
    found = {a.id: a.text for a in incarnon_melee(obex, chosen(obex, ["Balanced Stagger"]))}
    assert "Finisher loop" in found["incarnon_mechanic"]
    assert "Ash Blade Storm" in found["incarnon_mechanic_note"]
    assert "Balanced Stagger" not in found.get("incarnon_met", "")


def test_melee_list_is_built_off_the_request_loop(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deep review 01 R7: a heavy list answer never blocks the single request loop."""
    real = melee._list
    loops: list[asyncio.AbstractEventLoop | None] = []

    def watched(*args: Any) -> Any:
        try:
            loops.append(asyncio.get_running_loop())
        except RuntimeError:
            loops.append(None)
        return real(*args)

    monkeypatch.setattr(melee, "_list", watched)
    assert client.get("/api/melee").status_code == 200
    assert loops == [None]

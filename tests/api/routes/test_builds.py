import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.app import SERVED_CODE, create_app
from app.api.rate_limit import RateLimit
from app.gamedata.builds import WeaponBuilds
from app.gamedata.release import current
from app.gamedata.store import GameData
from app.optimize.builds import weapon_builds
from app.optimize.search import rounded
from app.pipeline import release_writer
from tests.conftest import ANSWER, Built, running_key
from tests.test_layers import ALLOWED

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def client(tmp_path: Path, gamedata: GameData, releases: Path) -> TestClient:
    app = create_app(web_dist=tmp_path / "missing", data=gamedata, releases=releases)
    app.state.rate_limit = RateLimit(rate=1e9, burst=10**9)
    return TestClient(app)


def test_plain_gun_builds_are_scored_like_calc(client: TestClient) -> None:
    response = client.get("/api/weapons/soma-prime/builds")
    assert response.status_code == 200
    body = response.json()
    assert response.headers["etag"].startswith(f'"{body["release"]}-')
    assert body["weapon"]["name"] == "Soma Prime"
    assert body["elements"] == []
    [variant] = body["variants"]
    assert len(variant["factions"]) == 8
    assert rounded(variant["max"]["build"]["dps"]["max_score"]) == variant["max"]["score"]
    recommended = variant["recommended"]
    assert rounded(1 / recommended["build"]["combat"]["score"]) == recommended["score"]
    for faction, stored in variant["factions"].items():
        scores = {f["faction"]: f["score"] for f in stored["build"]["combat"]["factions"]}
        assert rounded(1 / scores[faction]) == stored["score"]
    enemies = {e["unique_name"] for e in recommended["build"]["combat"]["enemies"]}
    assert set(variant["denominators"]) == enemies


def test_builds_list_what_was_not_calculated(client: TestClient) -> None:
    """U5: entries the search left out, each with the text it could not calculate."""
    rows = client.get("/api/weapons/soma-prime/builds").json()["not_modelled"]
    assert rows
    assert {r["support"] for r in rows} <= {"partial", "unsupported"}
    assert all(r["text"] for r in rows)
    assert "Serration" not in {r["name"] for r in rows}


def test_progenitor_gun_has_two_variants_and_element_rows(client: TestClient) -> None:
    body = client.get("/api/weapons/kuva-hind/builds").json()
    first, second = body["variants"]
    assert [r["element"] for r in body["elements"][:2]] == [first["element"], second["element"]]
    assert second["recommended"]["build"]["bonus_element"]["damage_type"] == second["element"]
    assert {b["status"] for b in second["factions"].values()} == {"what_if"}


def test_unchanged_release_answers_304(client: TestClient) -> None:
    etag = client.get("/api/weapons/soma-prime/builds").headers["etag"]
    again = client.get("/api/weapons/soma-prime/builds", headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.headers["etag"] == etag


@pytest.mark.parametrize("slug", ["nope", "..%2Fmanifest", "..%2F..%2Fgamedata%2Fmeta"])
def test_unknown_gun_is_404_and_never_names_another_file(client: TestClient, slug: str) -> None:
    response = client.get(f"/api/weapons/{slug}/builds")
    assert response.status_code == 404


def test_api_code_change_changes_the_etag(client: TestClient) -> None:
    """Review P2: the response is made by API code too; new code must not answer 304."""
    etag = client.get("/api/weapons/soma-prime/builds").headers["etag"]
    client.app.state.api_version = "other"  # type: ignore[attr-defined]
    again = client.get("/api/weapons/soma-prime/builds", headers={"If-None-Match": etag})
    assert again.status_code == 200 and again.headers["etag"] != etag


def test_etag_hashes_every_layer_the_api_runs() -> None:
    """Review P3: a change in optimizer code (e.g. `unmodelled`) must change the ETag too."""
    assert set(SERVED_CODE) == {"api", *ALLOWED["api"]}


def test_no_release_yet_answers_503(tmp_path: Path, gamedata: GameData) -> None:
    client = TestClient(create_app(web_dist=tmp_path, data=gamedata, releases=tmp_path))
    response = client.get("/api/weapons/soma-prime/builds")
    assert (response.status_code, response.json()["code"]) == (503, "no_release")


def test_release_of_other_data_answers_503(client: TestClient) -> None:
    app = client.app
    now = app.state.served  # type: ignore[attr-defined]
    app.state.served = replace(now, release=replace(now.release, dataset_hash="0" * 16))  # type: ignore[attr-defined]
    response = client.get("/api/weapons/soma-prime/builds")
    assert (response.status_code, response.json()["code"]) == (503, "release_mismatch")


def test_app_loads_its_data_from_the_current_release(tmp_path: Path, releases: Path) -> None:
    """C4: /calc and /builds read the same release."""
    with TestClient(create_app(web_dist=tmp_path, releases=releases)) as client:
        state = client.app.state  # type: ignore[attr-defined]
        assert state.served.data.meta.dataset_hash == state.served.release.dataset_hash
        assert client.get("/api/weapons/soma-prime/builds").status_code == 200


def test_unloadable_release_serves_gamedata_without_builds(tmp_path: Path, releases: Path) -> None:
    """A release from an older schema must not stop the app from starting."""
    broken = tmp_path / "releases"
    shutil.copytree(releases, broken)
    folder = current(broken)
    assert folder is not None
    (folder / "gamedata/meta.json").write_text('{"schema_version": 0}')
    with TestClient(create_app(web_dist=tmp_path, releases=broken)) as client:
        assert client.get("/api/health").status_code == 503
        response = client.get("/api/weapons/soma-prime/builds")
        assert (response.status_code, response.json()["code"]) == (503, "no_release")


def test_release_from_other_calculator_code_is_not_served(tmp_path: Path, releases: Path) -> None:
    """E10: builds made by other model code are never served as current; health says so."""
    stale = tmp_path / "releases"
    shutil.copytree(releases, stale)
    folder = current(stale)
    assert folder is not None
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["calculator_version"] = "0" * 16
    (folder / "manifest.json").write_text(json.dumps(manifest))
    with TestClient(create_app(web_dist=tmp_path, releases=stale)) as client:
        assert client.get("/api/health").json()["release"] is None
        response = client.get("/api/weapons/soma-prime/builds")
        assert (response.status_code, response.json()["code"]) == (503, "no_release")
    with TestClient(create_app(web_dist=tmp_path, releases=releases)) as client:
        health = client.get("/api/health")
        assert health.status_code == 200 and health.json()["status"] == "ok"
        assert health.json()["release"] == current(releases).name  # type: ignore[union-attr]


def test_pruned_release_answers_503(tmp_path: Path, gamedata: GameData, releases: Path) -> None:
    moved = tmp_path / "releases"
    shutil.copytree(releases, moved)
    client = TestClient(create_app(web_dist=tmp_path, data=gamedata, releases=moved))
    folder = current(moved)
    assert folder is not None
    shutil.rmtree(folder)  # what pruning does to a running server's release
    response = client.get("/api/weapons/soma-prime/builds")
    assert (response.status_code, response.json()["code"]) == (503, "release_gone")


def test_stored_and_calc_layouts_agree(client: TestClient) -> None:
    """E8: the editor's /calc layout for unchanged mods is the stored one."""
    recommended = client.get("/api/weapons/soma-prime/builds").json()["variants"][0]["recommended"]
    assert recommended["build"]["forma"] == recommended["forma"]
    assert set(recommended["without"]) >= set(
        m["mod"] for m in recommended["build"]["slots"] if m["mod"]
    )


def test_only_good_primers_carry_their_primer_build(
    tmp_path: Path, gamedata: GameData, releases: Path, soma_primer: Path
) -> None:
    """G49: a good primer's variants carry the Primer build with its numbers and how they
    were counted; other guns get none, so their page has no Primer tab."""
    folder = current(releases)
    assert folder is not None and (folder / "primers.json").is_file()
    app = create_app(web_dist=tmp_path / "missing", data=gamedata, releases=soma_primer)
    client = TestClient(app)
    body = client.get("/api/weapons/soma-prime/builds").json()
    assert body["good_primer"]
    for variant in body["variants"]:
        primer = variant["primer"]
        assert primer["boost"] >= 1 and primer["enemies"] >= 1
        assert primer["build"]["status"] in ("optimal", "best_found")
        assert primer["assumptions"]
        assert primer["build"]["auras"] == []  # G91: no aura on the Primer build
    other = client.get("/api/weapons/kuva-hind/builds").json()
    assert not other["good_primer"]
    assert all(v["primer"] is None for v in other["variants"])
    items = {w["slug"]: w for w in client.get("/api/weapons").json()["weapons"]}
    assert items["soma-prime"]["good_primer"] and not items["kuva-hind"]["good_primer"]


def test_builds_carry_shard_and_aura_advice(client: TestClient) -> None:
    """G91: shard steps and fitting auras with their names."""
    variant = client.get("/api/weapons/soma-prime/builds").json()["variants"][0]
    recommended = variant["recommended"]
    steps = recommended["shards"]["normal"]
    assert steps and all(s["score"] > recommended["score"] for s in steps)
    assert recommended["shards"]["tauforged"]
    auras = recommended["auras"]
    names = [a["name"] for a in auras]
    assert "Corrosive Projection" in names and "Rifle Amp" in names
    assert [a["score"] for a in auras] == sorted((a["score"] for a in auras), reverse=True)


def test_riven_advice_is_served_only_from_a_riven_release(
    tmp_path: Path, gamedata: GameData, client: TestClient
) -> None:
    """G95: a release built without --rivens has none; one built with it serves the
    traits to look for, as names and as game text at the average roll."""
    assert client.get("/api/weapons/soma-prime/builds").json()["variants"][0]["riven"] is None
    weapon = gamedata.weapon_by_slug["lex-prime"]
    stored = weapon_builds(gamedata, weapon, 20, rivens=True)
    folder = tmp_path / "riven-releases"
    key = running_key(gamedata.meta.dataset_hash, 20, rivens=True)
    release_writer.publish(
        folder, key, ROOT / "gamedata", ROOT / "reference", [stored], {weapon.slug}, answer=ANSWER
    )
    app = create_app(web_dist=tmp_path / "missing", data=gamedata, releases=folder)
    app.state.rate_limit = RateLimit(rate=1e9, burst=10**9)
    riven = TestClient(app).get("/api/weapons/lex-prime/builds").json()["variants"][0]["riven"]
    assert riven["riven_type"] == "Pistol"
    best = riven["positives"][0]
    assert best["score"] > riven["slot_free"]
    assert "|val|" not in best["name"] and best["name"] in best["text"]
    assert all(n["value"] < 0 for n in riven["negatives"])


def test_single_target_build_is_scored_without_galvanized_stacks(client: TestClient) -> None:
    """G100: stored score = its re-scored build (E8); /calc with single_target agrees."""
    for slug in ("soma-prime", "kuva-hind"):
        for variant in client.get(f"/api/weapons/{slug}/builds").json()["variants"]:
            single = variant["single_target"]
            assert rounded(1 / single["build"]["combat"]["score"]) == single["score"]
            b = single["build"]
            body = {
                "weapon": slug,
                "mods": [s["mod"] for s in b["slots"] if s["mod"]],
                "exilus": b["exilus"]["mod"] if b["exilus"] else None,
                "arcane": b["arcane"]["unique_name"] if b["arcane"] else None,
                "perks": b["perks"],
                "bonus_element": variant["element"],
                "single_target": True,
            }
            calc = client.post("/api/calc", json=body).json()
            assert rounded(1 / calc["combat"]["score"]) == single["score"]


def _published(tmp_path: Path, gamedata: GameData, stored: WeaponBuilds) -> TestClient:
    folder = tmp_path / "st-releases"
    key = running_key(gamedata.meta.dataset_hash, 20)
    weapon = gamedata.weapon_by_slug[stored.slug]
    release_writer.publish(
        folder, key, ROOT / "gamedata", ROOT / "reference", [stored], {weapon.slug}, answer=ANSWER
    )
    app = create_app(web_dist=tmp_path / "missing", data=gamedata, releases=folder)
    app.state.rate_limit = RateLimit(rate=1e9, burst=10**9)
    return TestClient(app)


@pytest.mark.parametrize("differs", [False, True])
def test_single_target_same_marks_a_build_equal_to_recommended(
    tmp_path: Path, gamedata: GameData, built: Built, differs: bool
) -> None:
    """The page hides the Single-target tab when it picks the Recommended build's mods,
    exilus, arcane and perks (in any slot order)."""
    stored = built("Soma Prime", 20)
    v = stored.variants[0]
    rec = v.recommended
    assert rec.mods
    mods = rec.mods[1:] if differs else list(reversed(rec.mods))
    single = rec.model_copy(update={"mods": mods, "score": rec.score / 2})
    variant = v.model_copy(update={"single_target": single})
    edited = stored.model_copy(update={"variants": [variant]})
    body = _published(tmp_path, gamedata, edited).get("/api/weapons/soma-prime/builds").json()
    shown = body["variants"][0]
    assert shown["single_target_same"] is not differs
    assert shown["single_target"]["score"] == single.score


def test_old_release_has_no_single_target(tmp_path: Path, gamedata: GameData, built: Built) -> None:
    stored = built("Soma Prime", 20)
    old = stored.variants[0].model_copy(update={"single_target": None})
    body = (
        _published(tmp_path, gamedata, stored.model_copy(update={"variants": [old]}))
        .get("/api/weapons/soma-prime/builds")
        .json()
    )
    assert body["variants"][0]["single_target"] is None
    assert body["variants"][0]["single_target_same"] is False


def _frame_client(tmp_path: Path, gamedata: GameData, built: Built) -> TestClient:
    """A release of Paris Prime, whose Guardian's Might needs Overshields (G118)."""
    return _published(tmp_path, gamedata, built("Paris Prime", 20))


def test_frame_build_is_served_and_scored_with_its_condition_met(
    tmp_path: Path, gamedata: GameData, built: Built
) -> None:
    """G118: stored score = its re-scored build, as /calc with frame scores it; without
    frame the Overshields line of Guardian's Might is not counted."""
    client = _frame_client(tmp_path, gamedata, built)
    [variant] = client.get("/api/weapons/paris-prime/builds").json()["variants"]
    frame = variant["frame"]
    b = frame["build"]
    assert rounded(1 / b["combat"]["score"]) == frame["score"]
    body = {
        "weapon": "paris-prime",
        "mods": [s["mod"] for s in b["slots"] if s["mod"]],
        "exilus": b["exilus"]["mod"] if b["exilus"] else None,
        "arcane": b["arcane"]["unique_name"] if b["arcane"] else None,
        "perks": b["perks"],
        "frame": True,
    }
    calc = client.post("/api/calc", json=body).json()
    assert rounded(1 / calc["combat"]["score"]) == frame["score"]
    might = {**body, "perks": ["Guardian's Might"]}
    met = client.post("/api/calc", json=might).json()["combat"]["score"]
    unmet = client.post("/api/calc", json={**might, "frame": False}).json()["combat"]["score"]
    assert met < unmet  # seconds per kill
    needs = {"Sprint Speed 1.2 or Higher", "Overshields"}
    assert set(variant["frame_needs"]) <= needs
    assert ("Overshields" in variant["frame_needs"]) == ("Guardian's Might" in b["perks"])


def test_gun_without_frame_perk_has_no_frame_build(client: TestClient) -> None:
    for slug in ("soma-prime", "kuva-hind"):
        for variant in client.get(f"/api/weapons/{slug}/builds").json()["variants"]:
            assert variant["frame"] is None
            assert (variant["frame_same"], variant["frame_needs"]) == (False, [])


def test_tier_list_ranks_by_recommended_not_the_frame_build(
    tmp_path: Path, gamedata: GameData, built: Built
) -> None:
    """G118: the tier list always uses the build without the frame condition."""
    stored = built("Paris Prime", 20)
    v = stored.variants[0]
    assert v.frame is not None
    faster = v.frame.model_copy(update={"score": v.recommended.score * 10})
    edited = stored.model_copy(update={"variants": [v.model_copy(update={"frame": faster})]})
    data = replace(gamedata, weapons=[gamedata.weapon_by_slug["paris-prime"]])
    folder = tmp_path / "frame-releases"
    key = running_key(gamedata.meta.dataset_hash, 20)
    release_writer.publish(
        folder, key, ROOT / "gamedata", ROOT / "reference", [edited], {"paris-prime"}, answer=ANSWER
    )
    app = create_app(web_dist=tmp_path / "missing", data=data, releases=folder)
    app.state.rate_limit = RateLimit(rate=1e9, burst=10**9)
    body = TestClient(app).get("/api/tiers/primary").json()
    [paris] = [g for t in body["tiers"] for g in t["guns"]]
    assert paris["kill_time"] == pytest.approx(1 / v.recommended.score)

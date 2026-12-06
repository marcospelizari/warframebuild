import json
from dataclasses import replace
from pathlib import Path

from app.answers.schemas.tiers import TierGun
from app.api.tier_lists import melee_tier_list, ranked_tiers, stand_in, tier_list
from app.domain.weapons.kinds import Category
from app.gamedata.release import Release, open_current
from app.gamedata.store import GameData
from tests.api.conftest import GUNS, MELEE, Pre100


def _data(gamedata: GameData) -> GameData:
    return replace(
        gamedata,
        weapons=[w for w in gamedata.weapons if w.name in GUNS],
        melee=[w for w in gamedata.melee if w.name in MELEE],
    )


def _release(releases: Path) -> Release:
    served = open_current(releases)
    assert served is not None
    return served


def _row(slug: str, kill_time: float) -> TierGun:
    return TierGun(slug=slug, kill_time=kill_time, capped=False, partial=False)


def test_stand_in_takes_single_target_only_when_asked_and_stored() -> None:
    assert stand_in(True, "single", "rec") == "single"
    assert stand_in(False, "single", "rec") == "rec"
    assert stand_in(True, None, "rec") == "rec"
    assert stand_in(True, [], ["rec"]) == ["rec"]


def test_ranked_tiers_bucket_by_ratio_to_the_fastest_ties_by_slug() -> None:
    rows = [_row("c", 1.0), _row("b", 0.5), _row("a", 1.0), _row("z", 100.0)]
    fastest, tiers = ranked_tiers(rows)
    assert fastest == 0.5
    by_name = {name: [r.slug for r in group] for name, _, group in tiers}
    assert by_name["S"] == ["b", "a", "c"]  # ratio 1 and 2: S is "up to 2x"
    assert by_name["F"] == ["z"]
    assert [name for name, _, _ in tiers] == ["S", "A", "B", "C", "D", "E", "F"]
    assert tiers[0][1] == 2.0 and tiers[-1][1] is None


def test_ranked_tiers_of_no_rows_are_empty() -> None:
    fastest, tiers = ranked_tiers([])
    assert fastest == 0.0 and all(group == [] for _, _, group in tiers)


def test_gun_tier_list_ranks_every_gun_of_the_class(gamedata: GameData, releases: Path) -> None:
    data, release = _data(gamedata), _release(releases)
    body = json.loads(tier_list(data, release, Category.PRIMARY))
    guns = [g for t in body["tiers"] for g in t["guns"]]
    primaries = sorted(w.slug for w in data.weapons if w.category == Category.PRIMARY)
    assert sorted(g["slug"] for g in guns) == primaries
    assert body["category"] == "primary" and body["release"] == release.id
    soma = release.builds("soma-prime").variants[0]
    by_slug = {g["slug"]: g for g in guns}
    assert by_slug["soma-prime"]["kill_time"] == 1 / soma.recommended.score
    single = json.loads(tier_list(data, release, Category.PRIMARY, "single_target"))
    assert single["build"] == "single_target"
    assert soma.single_target is not None
    ranked = {g["slug"]: g for t in single["tiers"] for g in t["guns"]}
    assert ranked["soma-prime"]["kill_time"] == 1 / soma.single_target.score


def test_gun_single_target_list_falls_back_to_recommended_before_g100(
    gamedata: GameData, releases: Path
) -> None:
    data, release = _data(gamedata), _release(releases)
    old = Pre100.of(release)
    rec = json.loads(tier_list(data, old, Category.PRIMARY))
    single = json.loads(tier_list(data, old, Category.PRIMARY, "single_target"))
    assert single["tiers"] == rec["tiers"]


def test_melee_tier_list_ranks_each_weapon_by_its_best_mode(
    gamedata: GameData, melee_releases: Path
) -> None:
    data, release = _data(gamedata), _release(melee_releases)
    body = json.loads(melee_tier_list(data, release))
    rows = {r["slug"]: r for t in body["tiers"] for r in t["weapons"]}
    assert sorted(rows) == sorted(w.slug for w in data.melee)
    builds = release.melee_builds("tenet-exec").builds
    best = max(
        (b for b in builds if b.faction is None and not b.single_target), key=lambda b: b.score
    )
    assert (rows["tenet-exec"]["mode"], rows["tenet-exec"]["kill_time"]) == (
        best.mode,
        1 / best.score,
    )
    old = Pre100.of(release)
    single = json.loads(melee_tier_list(data, old, "single_target"))
    assert single["tiers"] == json.loads(melee_tier_list(data, old))["tiers"]

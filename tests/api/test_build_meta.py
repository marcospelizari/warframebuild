import dataclasses
from pathlib import Path

from app.api.build_meta import melee_meta, stored, summary, weapon_meta
from app.gamedata.release import Release, open_current
from app.gamedata.store import GameData
from tests.api.conftest import Pre100

SCORED = "Calculated against level {} Steel Path enemies."


def _release(releases: Path) -> Release:
    served = open_current(releases)
    assert served is not None
    return served


def _broken(_: Release) -> None:
    raise ValueError("stale")


def test_stored_is_none_without_a_release_or_readable_builds(releases: Path) -> None:
    assert stored(None, lambda r: r.id) is None
    assert stored(_release(releases), _broken) is None
    assert stored(_release(releases), lambda r: r.id) == _release(releases).id


def test_summary_names_three_mods_forma_and_arcane(gamedata: GameData, releases: Path) -> None:
    build = _release(releases).builds("soma-prime").variants[0].recommended
    names = [gamedata.mod_by_id[m].name for m in build.mods if m in gamedata.mod_by_id]
    line = summary(gamedata, build)
    assert line.startswith(", ".join(names[:3]))
    assert line.endswith(".")
    if len(names) > 3:
        assert f" and {len(names) - 3} more mods" in line


def test_gun_and_melee_pages_share_title_and_text(gamedata: GameData, melee_releases: Path) -> None:
    release = _release(melee_releases)
    gun = weapon_meta(gamedata, release, gamedata.weapon_by_slug["soma-prime"], None)
    melee = melee_meta(gamedata, release, gamedata.melee_by_slug["skana-prime"], None)
    assert gun is not None and melee is not None
    assert gun.title == "Soma Prime build: mods, forma, arcane | warframeBuild"
    assert melee.title == "Skana Prime build: mods, forma, arcane | warframeBuild"
    for meta, slug in ((gun, "soma-prime"), (melee, "skana-prime")):
        assert meta.description.endswith(SCORED.format(gamedata.enemy_level))
        assert (meta.path, meta.image) == (f"/w/{slug}", f"/img/weapons/{slug}.png")
    murmur = melee_meta(gamedata, release, gamedata.melee_by_slug["skana-prime"], "the-murmur")
    assert murmur is not None and murmur.path == "/w/skana-prime/the-murmur"
    nobody = melee_meta(gamedata, release, gamedata.melee_by_slug["skana-prime"], "nobody")
    assert nobody is None


def test_single_target_page_is_a_404_only_for_builds_made_before_g100(
    gamedata: GameData, melee_releases: Path
) -> None:
    """G100, for both kinds: no stored builds -> the page; stored without one -> a 404."""
    release, old = _release(melee_releases), Pre100.of(_release(melee_releases))
    gun, melee = gamedata.weapon_by_slug["soma-prime"], gamedata.melee_by_slug["skana-prime"]
    pages = [
        (
            gun.name,
            gun.slug,
            [weapon_meta(gamedata, r, gun, "single-target") for r in (release, old, None)],
        ),
        (
            melee.name,
            melee.slug,
            [melee_meta(gamedata, r, melee, "single-target") for r in (release, old, None)],
        ),
    ]
    for name, slug, (page, before_g100, blank) in pages:
        assert page is not None
        assert page.title == f"{name} single-target build | warframeBuild"
        assert "without Galvanized kill stacks: " in page.description
        assert before_g100 is None
        assert blank is not None and blank.path == f"/w/{slug}/single-target"


def test_enemy_level_comes_from_the_enemy_data(gamedata: GameData) -> None:
    """Rule 2: the level in page text is read from enemies.json, never written in code."""
    enemies = [e.model_copy(update={"level": 130}) for e in gamedata.enemies]
    data = dataclasses.replace(gamedata, enemies=enemies)
    meta = weapon_meta(data, None, data.weapon_by_slug["lex-prime"], None)
    assert (
        meta is not None and meta.description == "Calculated against level 130 Steel Path enemies."
    )

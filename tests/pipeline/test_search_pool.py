from pathlib import Path
from typing import Any

import pytest

from app.domain.damage.damage_type import DamageType
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Weapon
from app.gamedata.store import GameData, load
from app.optimize import builds as gun_builds
from app.optimize.builds import weapon_builds
from app.optimize.melee import builds as melee_builds
from app.pipeline import search_pool
from app.pipeline.kept import gun_top, melee_tops
from tests.conftest import ROOT

FROZEN = ROOT / "tests/fixtures/gamedata"


def test_split_tasks_give_the_same_builds_as_one_process() -> None:
    """A gun's searches spread over workers (G16: same bytes as a sequential run)."""
    data = load(FROZEN)
    slugs = ["kuva-hind", "soma-prime", "lenz"]
    busy: dict[str, float] = {}
    pooled = search_pool.search(data, FROZEN, slugs, 3, 30, list, busy)
    by_slug = {b.slug: b.model_dump_json() for b in pooled}
    for slug in slugs:
        alone = weapon_builds(data, data.weapon_by_slug[slug], 30).model_dump_json()
        assert by_slug[slug] == alone, slug
    assert set(busy) == set(slugs) and all(t > 0 for t in busy.values())


def test_no_guns_no_pool(tmp_path: Path) -> None:
    data = load(FROZEN)
    assert search_pool.search(data, tmp_path / "missing", [], 2, 1, list) == []


def test_melee_runs_in_the_same_pool_as_guns() -> None:
    """G96: melee plans share the workers; same builds as one process."""
    data = load(FROZEN)
    melee = {w.slug: w for w in data.melee}
    slugs = ["lenz", "glaive-prime", "tenet-exec"]
    pooled = {
        b.slug: b.model_dump_json() for b in search_pool.search(data, FROZEN, slugs, 3, 8, list)
    }
    assert set(pooled) == set(slugs)
    for slug in ("glaive-prime", "tenet-exec"):
        alone = melee_builds.stored(melee_builds.weapon_builds(data, melee[slug], 8))
        assert pooled[slug] == alone.model_dump_json(), slug


def test_the_previous_release_is_the_gated_builds_else_the_seeding_ones() -> None:
    data = load(FROZEN)
    old = weapon_builds(data, data.weapon_by_slug["lenz"], 8)
    other = weapon_builds(data, data.weapon_by_slug["soma-prime"], 8)
    seen = search_pool._Seen(
        {}, {"lenz": old}, {}, {"lenz": other, "soma": other}, set(), 0, set(), {}
    )
    assert seen.previous("lenz") is old
    assert seen.previous("soma") is other
    assert seen.previous("braton") is None


def test_each_plan_gets_its_weapon_s_previous_element_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """G141: the pool hands a gun its previous element 1 and a melee weapon each mode's."""
    data = load(FROZEN)
    melee = {w.slug: w for w in data.melee}
    gun = weapon_builds(data, data.weapon_by_slug["kuva-hind"], 8)
    exec_ = melee_builds.stored(melee_builds.weapon_builds(data, melee["tenet-exec"], 8))
    got: dict[str, object] = {}
    gun_plan, melee_plan = gun_builds.plan, melee_builds.plan

    def spy_gun(data: GameData, weapon: Weapon, rivens: bool, previous: DamageType | None) -> Any:
        got[weapon.slug] = previous
        return gun_plan(data, weapon, rivens, previous)

    def spy_melee(data: GameData, weapon: MeleeWeapon, previous: Any) -> Any:
        got[weapon.slug] = previous
        return melee_plan(data, weapon, previous)

    monkeypatch.setattr(gun_builds, "plan", spy_gun)
    monkeypatch.setattr(melee_builds, "plan", spy_melee)
    seeds: dict[str, search_pool.Stored] = {"kuva-hind": gun, "tenet-exec": exec_}
    search_pool.search(data, FROZEN, ["kuva-hind", "tenet-exec"], 2, 8, list, seeds=seeds)
    assert got == {"kuva-hind": gun_top(gun), "tenet-exec": melee_tops(exec_)}

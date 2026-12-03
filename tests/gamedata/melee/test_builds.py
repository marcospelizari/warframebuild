import json

from app.domain.damage.damage_type import DamageType
from app.gamedata.melee.builds import MeleeBuild, MeleeElementRow, MeleeWeaponBuilds


def test_a_release_made_before_single_target_still_loads() -> None:
    """G100: older melee files have no `single_target` flag: every build is not one."""
    build = MeleeBuild(
        mode="normal",
        faction=None,
        element=None,
        mods=[],
        exilus=None,
        arcane=None,
        score=1.0,
        status="optimal",
        evaluations=1,
        forma=None,
        single_target=True,
    )
    raw = json.loads(
        MeleeWeaponBuilds(
            weapon="w", slug="w", polarities_unknown=False, builds=[build], elements=[]
        ).model_dump_json()
    )
    del raw["builds"][0]["single_target"]
    assert not MeleeWeaponBuilds.model_validate(raw).builds[0].single_target


def test_a_release_made_before_g108_still_loads() -> None:
    """No `budget_capped` (read as False: unknown) and no element row loadouts."""
    build = MeleeBuild(
        mode="normal",
        faction=None,
        element=None,
        mods=[],
        exilus=None,
        arcane=None,
        score=1.0,
        status="best_found",
        evaluations=1,
        forma=None,
        budget_capped=True,
    )
    row = MeleeElementRow(mode="normal", element=DamageType.HEAT, rank=1, searched=1.0)
    raw = json.loads(
        MeleeWeaponBuilds(
            weapon="w", slug="w", polarities_unknown=False, builds=[build], elements=[row]
        ).model_dump_json()
    )
    del raw["builds"][0]["budget_capped"], raw["elements"][0]["recommended"]
    loaded = MeleeWeaponBuilds.model_validate(raw)
    assert not loaded.builds[0].budget_capped and loaded.elements[0].recommended is None

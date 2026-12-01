import json

from app.gamedata.melee_builds import MeleeBuild, MeleeWeaponBuilds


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

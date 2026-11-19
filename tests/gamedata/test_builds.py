import json

from app.gamedata.builds import Build, Variant, WeaponBuilds

BUILD = Build(
    mods=["/Lotus/Upgrades/Mods/Rifle/WeaponDamageAmountMod"],
    exilus=None,
    arcane=None,
    perks=[],
    score=1.0,
    status="optimal",
    search_scope=[],
    evaluations=1,
    forma=None,
    costs={},
)


def test_a_release_made_before_single_target_still_loads() -> None:
    """G100 fields are optional: older builds files have neither."""
    variant = Variant(
        element=None,
        max=BUILD,
        recommended=BUILD,
        factions={},
        denominators={},
        single_target=BUILD,
    )
    raw = json.loads(
        WeaponBuilds(weapon="w", slug="w", variants=[variant], elements=[]).model_dump_json()
    )
    old = raw["variants"][0]
    del old["single_target"], old["single_target_riven"]
    loaded = WeaponBuilds.model_validate(raw).variants[0]
    assert loaded.single_target is None and loaded.single_target_riven is None
    assert loaded.recommended == BUILD

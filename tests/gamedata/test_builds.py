import json

from app.domain.damage.damage_type import DamageType
from app.gamedata.builds import Build, ElementRow, Variant, WeaponBuilds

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


def test_a_release_made_before_g108_still_loads() -> None:
    """No `budget_capped` (read as False: unknown) and no element row loadouts."""
    row = ElementRow(element=DamageType.HEAT, rank=1, searched=1.0, what_if=1.0, optimized=True)
    variant = Variant(element=None, max=BUILD, recommended=BUILD, factions={}, denominators={})
    raw = json.loads(
        WeaponBuilds(weapon="w", slug="w", variants=[variant], elements=[row]).model_dump_json()
    )
    del raw["variants"][0]["max"]["budget_capped"], raw["elements"][0]["recommended"]
    loaded = WeaponBuilds.model_validate(raw)
    assert not loaded.variants[0].max.budget_capped
    assert loaded.elements[0].recommended is None

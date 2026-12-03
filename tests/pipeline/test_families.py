"""Mod families (V4): derived from DE uniqueName stems and names, corrected by hand."""

import pytest

from app.gamedata.store import load
from app.pipeline.build.families import derive
from app.pipeline.errors import RefreshError
from app.pipeline.sources.de_export import mod_stem
from tests.conftest import ROOT

R = "/Lotus/Upgrades/Mods/Rifle/"
MODS = [
    {"uniqueName": R + "WeaponFireIterationsMod", "name": "Split Chamber", "_category": "primary"},
    {
        "uniqueName": R + "WeaponFireIterationsSPMod",
        "name": "Galvanized Chamber",
        "_category": "primary",
    },
    {
        "uniqueName": R + "Expert/WeaponFreezeDamageModExpert",
        "name": "Primed Cryo Rounds",
        "_category": "primary",
    },
    {"uniqueName": R + "WeaponFreezeDamageMod", "name": "Cryo Rounds", "_category": "primary"},
    {"uniqueName": R + "WeaponDamageAmountMod", "name": "Serration", "_category": "primary"},
    {
        "uniqueName": "/Lotus/Upgrades/Mods/DualSource/Rifle/SerratedRushMod",
        "name": "Amalgam Serration",
        "_category": "primary",
    },
    {
        "uniqueName": "/Lotus/Upgrades/Mods/Sets/Vigilante/PrimaryVigilanteArmamentsMod",
        "name": "Vigilante Armaments",
        "_category": "primary",
    },
]


def test_stem_drops_variant_suffixes() -> None:
    assert mod_stem(R + "WeaponFireIterationsSPMod") == "WeaponFireIterationsMod"
    assert mod_stem(R + "Expert/WeaponFreezeDamageModExpert") == "WeaponFreezeDamageMod"


def test_derived_families() -> None:
    families = derive(MODS, {})
    assert families[R + "WeaponFireIterationsSPMod"] == families[R + "WeaponFireIterationsMod"]
    assert families[R + "WeaponFireIterationsMod"] == "WeaponFireIterationsMod"
    assert families[R + "Expert/WeaponFreezeDamageModExpert"] == "WeaponFreezeDamageMod"
    amalgam = "/Lotus/Upgrades/Mods/DualSource/Rifle/SerratedRushMod"
    assert families[amalgam] == families[R + "WeaponDamageAmountMod"] == "WeaponDamageAmountMod"
    assert "/Lotus/Upgrades/Mods/Sets/Vigilante/PrimaryVigilanteArmamentsMod" not in families


def test_corrections_join_and_split() -> None:
    vigilante = "/Lotus/Upgrades/Mods/Sets/Vigilante/PrimaryVigilanteArmamentsMod"
    families = derive(
        MODS,
        {
            "join": [
                {
                    "id": "j",
                    "mods": [R + "WeaponFireIterationsMod", vigilante],
                    "verified": "2026-11-08",
                }
            ],
            "split": [
                {"id": "s", "mods": [R + "WeaponFireIterationsSPMod"], "verified": "2026-11-08"}
            ],
        },
    )
    assert families[vigilante] == families[R + "WeaponFireIterationsMod"]
    assert R + "WeaponFireIterationsSPMod" not in families


def test_correction_with_unknown_mod_fails() -> None:
    with pytest.raises(RefreshError, match="Nope"):
        derive(
            MODS,
            {
                "join": [
                    {
                        "id": "x",
                        "mods": [R + "WeaponFireIterationsMod", "/Nope"],
                        "verified": "2026-11-08",
                    }
                ]
            },
        )


def test_correction_without_verified_fails() -> None:
    """Review: unverified corrections would never be listed for re-check."""
    with pytest.raises(RefreshError, match="verified"):
        derive(MODS, {"join": [{"id": "x", "mods": [R + "WeaponFireIterationsMod"]}]})


def test_real_fixture_mods_get_families(paths) -> None:  # type: ignore[no-untyped-def]
    from app.pipeline.build import build

    mods = {m.name: m for m in build(paths.raw, paths.reference).mods}
    assert mods["Serration"].family == "WeaponDamageAmountMod"
    assert mods["Vigilante Armaments"].family is None


def test_prefixed_name_ending_with_a_mod_name_is_its_variant() -> None:
    """In-game check 2026-11-08: a variant cannot be equipped with its base mod."""
    p = "/Lotus/Upgrades/Mods/Pistol/"
    mods = [
        *MODS,
        {"uniqueName": R + "WeaponPunctureDepthMod", "name": "Metal Auger", "_category": "primary"},
        {
            "uniqueName": R + "ArgonakAmalgamMod",
            "name": "Amalgam Argonak Metal Auger",
            "_category": "primary",
        },
        {
            "uniqueName": R + "InvisibleDamageMod",
            "name": "Spectral Serration",
            "_category": "primary",
        },
        {"uniqueName": p + "WeaponPunctureDepthMod", "name": "Seeker", "_category": "primary"},
        {
            "uniqueName": "/Lotus/Upgrades/Mods/Sets/Augur/AugurSeekerMod",
            "name": "Augur Seeker",
            "_category": "primary",
        },
        {
            "uniqueName": "/Lotus/Upgrades/Mods/Shotgun/SweepingSerrationMod",
            "name": "Sweeping Serration",
            "_category": "primary",
        },
    ]
    families = derive(mods, {})
    assert families[R + "ArgonakAmalgamMod"] == families[R + "WeaponPunctureDepthMod"]
    assert families[R + "InvisibleDamageMod"] == families[R + "WeaponDamageAmountMod"]
    assert "/Lotus/Upgrades/Mods/Sets/Augur/AugurSeekerMod" not in families
    assert "/Lotus/Upgrades/Mods/Shotgun/SweepingSerrationMod" not in families


def test_checked_joins_in_reference_apply(paths) -> None:  # type: ignore[no-untyped-def]
    from app.pipeline.build import build

    mods = {m.name: m for m in build(paths.raw, paths.reference).mods}
    assert mods["Primed Chamber"].family == mods["Charged Chamber"].family is not None
    assert mods["Galvanized Aptitude"].family == mods["Rifle Aptitude"].family is not None


def test_mods_the_data_does_not_link_clash(paths) -> None:  # type: ignore[no-untyped-def]
    """R15 (arsenal, 2026-11-08) and saved Mod/Compatibility; the data does not link them."""
    from app.domain.families import clashes
    from app.pipeline.build import build

    mods = {m.name: m for m in build(paths.raw, paths.reference).mods}
    for base, dual in [
        ("Point Strike", "Critical Delay"),
        ("Blunderbuss", "Critical Deceleration"),
        ("Pistol Gambit", "Creeping Bullseye"),
        ("Thunderbolt", "Mending Shot"),  # saved Mod/Compatibility
        ("Fury", "Berserker Fury"),  # saved Mod/Compatibility:266; Karyst Prime had both
        ("Reflex Coil", "Galvanized Reflex"),  # Galvanized_Reflex:2, Galvanized_Mods:34; arsenal
        ("Melee Elementalist", "Galvanized Elementalist"),  # Galvanized_Elementalist:2; arsenal
    ]:
        pair = [(mods[n].unique_name, mods[n].family) for n in (base, dual)]
        assert clashes(pair) == [(mods[base].unique_name, mods[dual].unique_name)]


def test_committed_joins_of_the_partial_mods() -> None:
    """G102: Sacrificial Steel is the same mod as True Steel (Sacrificial_Steel:49); Split
    Flights cannot go with Split Chamber or Galvanized Chamber (Split_Flights:46)."""
    family = {m.name: m.family for m in load(ROOT / "gamedata").mods.mods}
    assert family["True Steel"] is not None
    assert family["Sacrificial Steel"] == family["True Steel"]
    assert family["Split Chamber"] is not None
    assert family["Split Flights"] == family["Split Chamber"] == family["Galvanized Chamber"]

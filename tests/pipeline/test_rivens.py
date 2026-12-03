import copy
import json
from typing import Any

import pytest

from app.domain.mods.effects import Stat
from app.domain.mods.rivens import TraitValue
from app.gamedata.rivens import Rivens
from app.pipeline.build import rivens
from app.pipeline.errors import RefreshError
from app.pipeline.refresh import Paths
from app.pipeline.sources import export_plus, load_json

TITLES = {"Riven_Mods": "Riven_Mods"}


def _table(paths: Paths) -> dict[str, Any]:
    return json.loads((paths.reference / rivens.FILE).read_text())  # type: ignore[no-any-return]


def _build(paths: Paths, table: dict[str, Any]) -> Rivens:
    upgrades = load_json(paths.raw / "de/ExportUpgrades_en.json")["ExportUpgrades"]  # type: ignore[index]
    return rivens.build(table, upgrades, export_plus.load(paths.raw), TITLES)


def test_each_type_gets_the_normal_trait_pool(paths: Paths) -> None:
    built = _build(paths, _table(paths))
    types = {t.name: t for t in built.types}
    assert set(types) == {"Rifle", "Shotgun", "Pistol"}
    spliced = set(_table(paths)["spliced"])
    for t in types.values():
        assert len(t.traits) == 24  # 38 DE traits less the 14 spliced (Riven_Mods:1306)
        assert spliced.isdisjoint(x.tag for x in t.traits)
        assert all(x.effects.support == "full" for x in t.traits)
    assert types["Shotgun"].compat_class == "/Lotus/Weapons/Tenno/Shotgun/LotusShotgun"
    assert {t.base_drain for t in types.values()} == {10}  # export-plus unveiled riven


@pytest.mark.parametrize(
    ("riven", "tag", "base"),
    [  # the wiki's rank 8 base values (Riven_Mods:880, :850)
        ("Rifle", "WeaponFireIterationsMod", 0.9),
        ("Shotgun", "WeaponFireIterationsMod", 1.197),
        ("Pistol", "WeaponFireIterationsMod", 1.197),
        ("Rifle", "WeaponDamageAmountMod", 1.65),
        ("Pistol", "WeaponDamageAmountMod", 2.196),
    ],
)
def test_coefficients_match_the_wiki_base_values(
    paths: Paths, riven: str, tag: str, base: float
) -> None:
    built = _build(paths, _table(paths))
    t = next(t for t in built.types if t.name == riven)
    trait = next(x for x in t.traits if x.tag == tag)
    assert trait.coefficient * built.scale * (built.max_rank + 1) == pytest.approx(base, abs=5e-4)


def test_traits_are_parsed_at_one_unit(paths: Paths) -> None:
    rifle = next(t for t in _build(paths, _table(paths)).types if t.name == "Rifle")
    by_tag = {x.tag: x for x in rifle.traits}
    (multishot,) = by_tag["WeaponFireIterationsMod"].effects.effects
    assert (multishot.stat, multishot.value) == (Stat.MULTISHOT, 1.0)
    (corpus,) = by_tag["WeaponFactionDamageCorpus"].effects.effects
    assert (corpus.stat, corpus.value) == (Stat.FACTION_DAMAGE, 2.0)  # x(1 + v), v = 1
    (fire_rate,) = by_tag["WeaponFireRateMod"].effects.effects
    assert fire_rate.class_values == {"Bow": 2.0}
    assert by_tag["WeaponZoomFovMod"].effects.effects == []  # utility: no damage effect


def test_traits_store_a_name_and_how_their_value_reads(paths: Paths) -> None:
    """G146: DE's `|val|` markup stays in the adapter."""
    rifle = next(t for t in _build(paths, _table(paths)).types if t.name == "Rifle")
    by_tag = {x.tag: (x.name, x.shown_as) for x in rifle.traits}
    assert by_tag["WeaponFireIterationsMod"] == ("Multishot", TraitValue.PERCENT)
    assert by_tag["WeaponFactionDamageCorpus"] == ("Damage to Corpus", TraitValue.FACTOR)
    assert by_tag["WeaponPunctureDepthMod"] == ("Punch Through", TraitValue.PLAIN)


def test_a_trait_text_without_a_leading_value_fails() -> None:
    with pytest.raises(RefreshError, match="does not start with"):
        rivens._shape("Critical Chance |val|%", "Rifle riven X")


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (lambda t: t.pop("verified"), "keys must be"),
        (lambda t: t.update(source=["Nope:1"]), "saved page"),
        (lambda t: t["spliced"].append("WeaponNope"), "tags not in DE"),
        (lambda t: t["no_curse"].append("WeaponNope"), "tags not in DE"),
        (lambda t: t["types"]["Rifle"].update(unveiled="/Nope"), "not in DE"),
        (lambda t: t["shapes"][0].update(curse_factor=0.5), "rivens.json"),
        (lambda t: t.update(max_rank=9), "does not match max_rank"),
    ],
)
def test_bad_rows_stop_the_refresh(paths: Paths, change: Any, error: str) -> None:
    table = copy.deepcopy(_table(paths))
    change(table)
    with pytest.raises(RefreshError, match=error):
        _build(paths, table)

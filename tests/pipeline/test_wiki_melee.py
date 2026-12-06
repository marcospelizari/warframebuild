from pathlib import Path

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.mods.polarity import Polarity
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wiki import melee as wiki_melee

ROW = '\t["{name}"] = {{ Class = "Sword", InternalName = "/{name}", {extra} }},\n'


def _module(tmp_path: Path, *rows: str) -> Path:
    (tmp_path / f"{wiki_melee.MODULE}{wiki_melee.SUFFIX}").write_text(
        "return {\n" + "".join(rows) + "}"
    )
    return tmp_path


def test_missing_polarities_are_unknown_and_empty_ones_are_none(tmp_path: Path) -> None:
    folder = _module(
        tmp_path,
        ROW.format(name="A", extra='Polarities = { "Madurai", "Zenurik" }'),
        ROW.format(name="B", extra="Polarities = { }"),
        ROW.format(name="C", extra='Traits = { "Incarnon" }, Family = "Cee"'),
    )
    rows = wiki_melee.load(folder)
    assert rows["/A"].polarities == [Polarity.MADURAI, Polarity.ZENURIK]
    assert rows["/B"].polarities == []
    assert rows["/C"].polarities is None and rows["/C"].native_incarnon
    assert (rows["/A"].family, rows["/C"].family) == (None, "Cee")


def test_an_unknown_polarity_stops_the_refresh(tmp_path: Path) -> None:
    folder = _module(tmp_path, ROW.format(name="A", extra='Polarities = { "Penjaga" }'))
    with pytest.raises(RefreshError, match="unknown polarity"):
        wiki_melee.load(folder)


def test_an_unknown_class_stops_the_refresh(tmp_path: Path) -> None:
    folder = _module(tmp_path, ROW.format(name="A", extra="").replace("Sword", "Greatsword"))
    with pytest.raises(RefreshError, match="unknown Class 'Greatsword'"):
        wiki_melee.load(folder)


GLAIVE = '\t["G"] = {{ Class = "Glaive", InternalName = "/G", Attacks = {{ {attacks} }} }},\n'
THROW = (
    '{ AttackName = "Throw", CritChance = 0.2, CritMultiplier = 2, StatusChance = 0.3, '
    'Damage = { Slash = 100 }, FireRate = 1.25, ForcedProcs = { "Ragdoll" } }'
)
EXPLOSION = (
    '{ AttackName = "Throw Recall Explosion", CritChance = 0.2, CritMultiplier = 2, '
    'StatusChance = 0.3, Damage = { Blast = 296 }, FireRate = 1.25, ForcedProcs = { "Impact" }, '
    "Falloff = { EndRange = 4.8, Reduction = 0.4, StartRange = 0 } }"
)


def test_glaives_keep_their_throw_and_explosion(tmp_path: Path) -> None:
    folder = _module(
        tmp_path,
        GLAIVE.format(attacks=f"{THROW}, {EXPLOSION}"),
        ROW.format(name="S", extra='ExilusPolarity = "Naramon"'),
    )
    rows = wiki_melee.load(folder)
    throw = rows["/G"].throw
    assert throw is not None and rows["/S"].throw is None
    assert (throw.throw.fire_rate, throw.throw.damage) == (1.25, {DamageType.SLASH: 100.0})
    assert throw.explosion.forced_procs == [DamageType.IMPACT]
    assert (throw.radius, throw.edge_damage) == (4.8, 0.6)
    assert rows["/S"].exilus_polarity == Polarity.NARAMON


def test_a_glaive_without_its_explosion_stops_the_refresh(tmp_path: Path) -> None:
    folder = _module(tmp_path, GLAIVE.format(attacks=THROW))
    with pytest.raises(RefreshError, match="glaive without attacks"):
        wiki_melee.load(folder)


def test_an_explosion_without_falloff_stops_the_refresh(tmp_path: Path) -> None:
    bad = EXPLOSION.replace(
        "Falloff = { EndRange = 4.8, Reduction = 0.4, StartRange = 0 }", "X = 1"
    )
    folder = _module(tmp_path, GLAIVE.format(attacks=f"{THROW}, {bad}"))
    with pytest.raises(RefreshError, match="Falloff"):
        wiki_melee.load(folder)

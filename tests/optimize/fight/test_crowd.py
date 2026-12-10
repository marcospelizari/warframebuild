from dataclasses import replace

import pytest

from app.domain.enemies.combat import Outcome
from app.domain.weapons.forms import Form
from app.gamedata.enemies import Enemy
from app.gamedata.models import Mod, Weapon
from app.gamedata.store import GameData
from app.optimize.fight import crowd as fight_crowd
from app.optimize.fight.area import aoe_parts
from app.optimize.fight.combat import Combat, combat, fight_target, group_key
from app.optimize.fight.crowd import crowd_combat
from app.optimize.fight.kill_stacks import off_clock, per_faction
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.fight.timeline import Timeline
from app.optimize.fight.timeline.cycle import never_transmuting
from app.optimize.scoring.objectives import combat_objective, combat_of, max_objective
from app.optimize.scoring.single_target import single_target


def _gun(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _mods(data: GameData, weapon: Weapon, names: list[str]) -> list[Mod]:
    return [
        next(m for m in data.mods.mods if m.name == n and m.category == weapon.mod_category)
        for n in names
    ]


def _lo(data: GameData, gun: str, mods: list[str], form: Form | None = None) -> Loadout:
    w = _gun(data, gun)
    inc = data.incarnon_by_id.get(w.unique_name)
    return loadout(w, _mods(data, w, mods), None, inc, form=form, sets=data.set_by_id)


def _one(data: GameData) -> GameData:
    return replace(data, single_target=True)


GAS = ["Serration", "Hellfire", "Infected Clip", "Split Chamber"]
ELECTRICITY = ["Serration", "Stormbringer", "Split Chamber"]
BLAST = ["Serration", "Hellfire", "Cryo Rounds", "Split Chamber"]
PLAIN = ["Serration", "Split Chamber", "Point Strike", "Vital Sense"]


def test_no_area_damage_scores_exactly_as_one_target(gamedata: GameData) -> None:
    lo = _lo(gamedata, "Soma Prime", PLAIN)
    assert aoe_parts(lo) is None
    one = combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    many = crowd_combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    assert many.score == one.score and many.factions == one.factions
    assert all(r.crowd is None for r in many.enemies)


def _weak(data: GameData) -> GameData:
    """Enemies a 4-mod build kills: Blast stacks detonate on death (Blast_Damage:23, :65)."""
    enemies = [
        e.model_copy(update={"health": e.health / 50, "shield": e.shield / 50})
        for e in data.enemies
    ]
    return replace(data, enemies=enemies)


@pytest.mark.parametrize("mods", [GAS, ELECTRICITY, BLAST], ids=["gas", "electricity", "blast"])
def test_area_statuses_raise_recommended_and_faction_scores(
    gamedata: GameData, mods: list[str], dense_crowd: float
) -> None:
    data = _weak(gamedata) if mods is BLAST else gamedata
    lo = _lo(data, "Soma Prime", mods)
    for faction in (None, "Grineer"):
        objective = combat_objective(data, faction)
        assert objective(lo) > combat_objective(_one(data), faction)(lo)


def test_area_statuses_count_when_the_form_never_starts(
    gamedata: GameData, dense_crowd: float
) -> None:
    """A gauge that fills after the fight: the normal form's Gas ticks still reach around."""
    lo = _lo(gamedata, "Soma Prime", GAS)
    assert lo.fired.gauge is not None
    slow = lo.fired.gauge.model_copy(update={"hits": 1000})
    lo = replace(lo, fired=replace(lo.fired, gauge=slow))
    assert combat_objective(gamedata)(lo) > combat_objective(_one(gamedata))(lo)


def test_area_status_crowd_keeps_each_targets_own_fight(
    gamedata: GameData, dense_crowd: float
) -> None:
    """Each target's outcome is its single-target fight's, both off the clock (G165), in the
    form its faction keeps (the normal form alone aims at heads, G166)."""
    lo = _lo(gamedata, "Soma Prime", GAS)

    def single(x: Loadout, fought: list[Enemy]) -> Combat:
        return combat(x, fought, gamedata.factions, gamedata.status_rules)

    cycled = off_clock(lo, gamedata.enemies, single)
    alone = off_clock(never_transmuting(lo), gamedata.enemies, single)
    many = combat_of(gamedata, lo, gamedata.enemies)
    assert lo.mark is None and many.aimed  # both forms kept
    kept = [
        (n if r.enemy.faction in many.aimed else c).outcome
        for r, c, n in zip(many.enemies, cycled.enemies, alone.enemies, strict=True)
    ]
    assert [r.outcome for r in many.enemies] == kept
    assert all(r.cost <= r.outcome.cost for r in many.enemies)
    assert any(r.cost < r.outcome.cost for r in many.enemies)


def test_radial_aoe_parts_raise_the_crowd_score(gamedata: GameData) -> None:
    lo = _lo(gamedata, "Atomos", ["Hornet Strike"], form="incarnon")
    area = aoe_parts(lo)
    assert area is not None
    assert combat_objective(gamedata)(lo) > combat_objective(_one(gamedata))(lo)


def test_single_target_and_max_stay_one_target(gamedata: GameData) -> None:
    """Single-target data fights one target, off the clock as a crowd's would be (G165)."""
    lo = _lo(gamedata, "Soma Prime", GAS)
    single = single_target(gamedata)
    assert single.single_target

    def target(x: Loadout, fought: list[Enemy]) -> Combat:
        return combat(x, fought, single.factions, single.status_rules)

    cycled = off_clock(lo, single.enemies, target)
    one = per_faction(cycled, off_clock(never_transmuting(lo), single.enemies, target))
    assert combat_objective(single)(lo) == 1 / one.score
    assert max_objective(gamedata)(lo) == max_objective(_one(gamedata))(lo)


def test_a_split_shots_aoe_part_reaches_the_crowd(gamedata: GameData, dense_crowd: float) -> None:
    """Torid's normal shot: the grenade's Poison Cloud is its own AoE part (falloff end 3 m)
    and raises the crowd score; DE's summary as one part has none."""
    lo = _lo(gamedata, "Torid", PLAIN, form="normal")
    area = aoe_parts(lo)
    assert area is not None
    assert [a.name for _, a in area.parts if a] == ["Poison Cloud"]
    whole = lo.weapon.model_copy(update={"shot_parts": []})
    summary = loadout(whole, _mods(gamedata, whole, PLAIN), form="normal")
    assert aoe_parts(summary) is None
    assert combat_objective(gamedata)(lo) > combat_objective(gamedata)(summary)
    assert combat_objective(gamedata)(lo) > combat_objective(_one(gamedata))(lo)


STRUN = [
    "Critical Deceleration",
    "Frail Momentum",
    "Primed Ravage",
    "Primed Point Blank",
    "Galvanized Hell",
    "Shotgun Barrage",
    "Scattering Inferno",
    "Primed Chilling Grasp",
]


def _strun(data: GameData) -> Loadout:
    """Strun Prime in Incarnon Form: its AoE part (4 m, Blast) gives the enemies around
    Blast stacks of their own."""
    w = _gun(data, "Strun Prime")
    inc = data.incarnon_by_id.get(w.unique_name)
    perks = ["Blazing Barrel", "Elemental Balance"]
    return loadout(w, _mods(data, w, STRUN), None, inc, perks, sets=data.set_by_id)


def _alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """The crowd without the bursts of the enemies around the target (before PLAN G163)."""
    make = fight_crowd._Crowd._make
    monkeypatch.setattr(
        fight_crowd._Crowd, "_make", lambda self, *a: replace(make(self, *a), neighbours=[])
    )


def test_ring_enemies_bursts_speed_up_the_target_and_the_crowd(
    gamedata: GameData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enemies around with 10 stacks or dying with stacks detonate on the target and their
    neighbours in 5 m (Blast_Damage:23, :46-59, :65)."""
    lo = _strun(gamedata)
    args = gamedata.enemies, gamedata.factions, gamedata.status_rules
    now = crowd_combat(lo, *args)
    _alone(monkeypatch)
    before = crowd_combat(lo, *args)
    assert now.score < before.score
    pairs = list(zip(now.enemies, before.enemies, strict=True))
    assert all(a.cost <= b.cost for a, b in pairs)
    assert any((a.outcome.ttk or 99) < (b.outcome.ttk or 99) for a, b in pairs)  # the target
    rings = [(x, y) for a, b in pairs for (_, x), (_, y) in zip(a.around, b.around, strict=True)]
    assert all(x <= y for x, y in rings) and any(x < y for x, y in rings)


def test_bursts_add_no_blast_stacks(gamedata: GameData) -> None:
    """A burst deals damage only (PLAN G163): the stacks around are the shots' alone."""
    lo = _strun(gamedata)
    single = combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    crowd = fight_crowd._Crowd(lo, gamedata.status_rules, single.conditions)
    key = group_key(lo, gamedata.enemies[0])
    around = crowd.around(key)
    assert around.neighbours and any(r.on is not None and r.on.blast_stacks for r in around.rings)
    own = Timeline(lo, single.conditions, *key, gamedata.status_rules)
    own.events()
    assert around.stacks == own.blast_stacks
    target = fight_target(gamedata.enemies[0], {})
    bursts = [[(0.1, 1.0)] for _ in around.rings]
    crowd.target_fight(key, bursts, target, Outcome(None, 0.0, 1.0))
    assert crowd.around(key).stacks == own.blast_stacks


@pytest.mark.parametrize(
    ("gun", "mods", "form"),
    [
        ("Torid", PLAIN, "normal"),
        ("Atomos", ["Hornet Strike"], "incarnon"),
        ("Soma Prime", BLAST, None),
    ],
    ids=["torid", "atomos", "soma-blast-no-aoe"],
)
def test_no_ring_blast_stacks_keep_the_score(
    gamedata: GameData,
    monkeypatch: pytest.MonkeyPatch,
    gun: str,
    mods: list[str],
    form: Form | None,
) -> None:
    lo = _lo(gamedata, gun, mods, form)
    args = gamedata.enemies, gamedata.factions, gamedata.status_rules
    now = crowd_combat(lo, *args)
    _alone(monkeypatch)
    before = crowd_combat(lo, *args)
    assert now.score == before.score and now.enemies == before.enemies

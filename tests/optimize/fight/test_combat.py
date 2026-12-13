import math
from dataclasses import replace

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import INDEX
from app.domain.mods.effects import Effect, Stat, Support
from app.domain.status.blast import blast_proc
from app.domain.status.procs import expected_procs, proc_shares
from app.domain.weapons.class_mechanics import beam_ramp
from app.domain.weapons.fire_rate import shot_times
from app.domain.weapons.headshot import Head
from app.gamedata.enemies import Enemy
from app.gamedata.models import Effects, Mod, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.combat import Group, Horizon, Key, combat, combined, group_key, timeline
from app.optimize.fight.loadout import BuildError, Loadout, loadout


def _weapon(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _enemy(data: GameData, name: str) -> Enemy:
    return next(e for e in data.enemies if e.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def test_sniper_hits_the_enemy_head_with_the_shot_combo(gamedata: GameData) -> None:
    """Rubico Prime (minimum combo 1): the first shot already builds 1.5x (G73 screenshots),
    lands at one interval (G72) on the Lancer's 3x headcrit head (Enemy_Body_Parts:322)."""
    lo = loadout(_weapon(gamedata, "Rubico Prime"), [])
    shot = lo.shot(lo.head_bonuses(True))
    first = timeline(lo, _enemy(gamedata, "Lancer"), gamedata.status_rules)[0]
    assert first.time == pytest.approx(1 / shot.rate)
    expected = shot.hits[0].average_shot(head=Head(3.0, critical=True)) * 1.5
    assert math.fsum(first.armored) == pytest.approx(expected)


def test_enemy_without_a_head_spot_takes_body_hits_without_headshot_bonuses(
    gamedata: GameData,
) -> None:
    """Argon Scope needs weak-point hits: none on the Lumbering Fragment (no headshot spot,
    Enemy_Body_Parts:840); aiming bonuses (zoom) still count."""
    lo = loadout(_weapon(gamedata, "Rubico Prime"), _mods(gamedata, "Argon Scope"))
    aimed = lo.shot(lo.head_bonuses(False)).hits[0]
    first = timeline(lo, _enemy(gamedata, "Lumbering Fragment"), gamedata.status_rules)[0]
    assert math.fsum(first.armored) == pytest.approx(aimed.average_shot() * 1.5)
    triggered = lo.shot(lo.head_bonuses(True)).hits[0]
    assert triggered.critical_chance > aimed.critical_chance  # what a head would add


def test_target_acquired_reaches_the_head_hit(gamedata: GameData) -> None:
    """G73 through the build path: Rubico Prime with Target Acquired, non-crit head hit on a
    3x head = body x 3 x 1.6 (Simulacrum: body 381, head 1.8k)."""
    lo = loadout(_weapon(gamedata, "Rubico Prime"), _mods(gamedata, "Target Acquired"))
    hit = lo.shot(lo.head_bonuses(True)).hits[0]
    no_crit = -hit.head_critical_chance
    head = hit.hit_factor(head=Head(3.0, critical=True), chance_add=no_crit)
    body = hit.hit_factor(chance_add=-hit.critical_chance)
    assert head / body == pytest.approx(3 * 1.6)


def test_charge_weapon_first_shot_at_the_charge_time(gamedata: GameData) -> None:
    """G72: Opticor (2 s charge, then 1 s between shots) lands its first shot at 2 s."""
    events = timeline(
        loadout(_weapon(gamedata, "Opticor"), []), _enemy(gamedata, "Lancer"), gamedata.status_rules
    )
    assert events[0].time == pytest.approx(2.0)


def test_beam_ramps_up_on_the_target(gamedata: GameData) -> None:
    """Continuous_Weapon (checklist, Beam ramp-up): 20% at first contact, 100% at 0.6 s."""
    lo = loadout(_weapon(gamedata, "Ignis Wraith"), [])
    events = timeline(lo, _enemy(gamedata, "Charger"), gamedata.status_rules)
    full = lo.shot(lo.body_bonuses()).hits[0].average_shot()
    first = events[0]
    assert math.fsum(first.armored) == pytest.approx(full * beam_ramp(0.2, first.time))
    late = next(e for e in events if e.time > 0.7)
    assert math.fsum(late.armored) >= full


def test_slash_procs_tick_without_armor_one_second_after_the_hit(gamedata: GameData) -> None:
    lo = loadout(_weapon(gamedata, "Soma Prime"), [])
    events = timeline(lo, _enemy(gamedata, "Lancer"), gamedata.status_rules)
    first_shot = events[0].time
    tick = next(e for e in events if e.unarmored[INDEX[DamageType.SLASH]] > 0)
    assert tick.time == pytest.approx(first_shot + 1.0)
    assert tick.armored[INDEX[DamageType.SLASH]] == 0 or tick.time != first_shot


def _stacks(lo: Loadout, dt: DamageType, at: float, seconds: float) -> float:
    """Expected stacks at `at`: procs per shot x shots in the window before it."""
    shot = lo.shot(lo.body_bonuses())
    hit = shot.hits[0]
    per_shot = expected_procs(hit.status_chance, proc_shares(hit.damage))[dt] * hit.multishot
    times = shot_times(shot.firing, shot.rate_factor, at)
    before = at - 1e-6  # the model's own tolerance: a shot never counts at its own time
    return per_shot * sum(1 for t in times if before - seconds < t < before)


def test_corrosive_procs_strip_armor_over_time(gamedata: GameData) -> None:
    lo = loadout(_weapon(gamedata, "Soma Prime"), _mods(gamedata, "Infected Clip", "Stormbringer"))
    events = timeline(lo, _enemy(gamedata, "Heavy Gunner"), gamedata.status_rules)
    assert events[0].armor_kept == 1.0  # no stack before the first hit lands
    last = events[-1]
    stacks = _stacks(lo, DamageType.CORROSIVE, last.time, 8.0)  # 8 s each (Corrosive_Damage:21)
    assert last.armor_kept == pytest.approx(
        1 - gamedata.status_rules.stacking(DamageType.CORROSIVE).value(stacks)
    )
    assert last.armor_kept < events[len(events) // 4].armor_kept < 1


def test_viral_procs_amplify_health_damage(gamedata: GameData) -> None:
    lo = loadout(_weapon(gamedata, "Soma Prime"), _mods(gamedata, "Infected Clip", "Cryo Rounds"))
    events = timeline(lo, _enemy(gamedata, "Lancer"), gamedata.status_rules)
    last = events[-1]
    stacks = _stacks(lo, DamageType.VIRAL, last.time, 6.0)
    assert events[0].viral == 1.0
    assert last.viral == pytest.approx(
        1 + gamedata.status_rules.stacking(DamageType.VIRAL).value(stacks)
    )


def test_combat_scores_every_enemy_and_faction(gamedata: GameData) -> None:
    lo = loadout(_weapon(gamedata, "Soma Prime"), _mods(gamedata, "Serration"))
    c = combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    assert len(c.enemies) == len(gamedata.enemies)
    assert set(c.factions) == {e.faction for e in gamedata.enemies}
    logs = [math.log(v) for v in c.factions.values()]
    assert c.score == pytest.approx(math.exp(sum(logs) / len(logs)))
    killed = [r for r in c.enemies if r.outcome.ttk is not None]
    assert all(r.outcome.cost == r.outcome.ttk for r in killed)


def test_more_damage_kills_faster(gamedata: GameData) -> None:
    soma = _weapon(gamedata, "Soma Prime")
    plain = combat(
        loadout(soma, []), gamedata.enemies, gamedata.factions, gamedata.status_rules
    ).score
    modded = combat(
        loadout(soma, _mods(gamedata, "Serration", "Split Chamber")),
        gamedata.enemies,
        gamedata.factions,
        gamedata.status_rules,
    ).score
    assert modded < plain


def test_vectis_incarnon_counts_three_embed_hits(gamedata: GameData) -> None:
    vectis = _weapon(gamedata, "Vectis Prime")
    incarnon = gamedata.incarnon_by_id[vectis.unique_name]
    parts = [a for a in incarnon.attacks if a == "Incarnon Form Embed AoE"]
    assert len(parts) == 3  # PLAN G75, video evidence
    lo = loadout(vectis, [], None, incarnon)
    assert len(lo.parts) == 4


def test_blast_stack_hits_its_target_after_the_fuse(gamedata: GameData) -> None:
    """Blast_Damage: each stack deals 0.3 x modded base x crit when its 1.5 s fuse ends."""
    lo = loadout(_weapon(gamedata, "Soma Prime"), _mods(gamedata, "Hellfire", "Cryo Rounds"))
    events = timeline(lo, _enemy(gamedata, "Charger"), gamedata.status_rules)
    hit = lo.shot(lo.body_bonuses()).hits[0]
    per_shot = expected_procs(hit.status_chance, proc_shares(hit.damage))[DamageType.BLAST]
    fuse_end = events[0].time + 1.5  # between two shots (every 1/15 s): only the stack hit
    first_blast = next(e for e in events if abs(e.time - fuse_end) < 1e-6)
    stack = blast_proc(
        gamedata.status_rules.blast, hit.modded_base, hit.hit_factor()
    )  # no Puncture stack yet on shot 1
    assert first_blast.armored[INDEX[DamageType.BLAST]] == pytest.approx(
        per_shot * hit.multishot * stack
    )
    assert sum(first_blast.armored) == first_blast.armored[INDEX[DamageType.BLAST]]


def test_bane_multiplies_hits_against_its_faction_only(gamedata: GameData) -> None:
    soma = _weapon(gamedata, "Soma Prime")
    bane = _mods(gamedata, "Bane of Grineer")
    lancer, crewman = _enemy(gamedata, "Lancer"), _enemy(gamedata, "Crewman")
    factor = bane[0].effects.effects[0].value  # x1.3, a separate multiplier
    plain = math.fsum(timeline(loadout(soma, []), lancer, gamedata.status_rules)[0].armored)
    banned = math.fsum(timeline(loadout(soma, bane), lancer, gamedata.status_rules)[0].armored)
    assert banned == pytest.approx(plain * factor)
    other = math.fsum(timeline(loadout(soma, bane), crewman, gamedata.status_rules)[0].armored)
    assert other == pytest.approx(
        math.fsum(timeline(loadout(soma, []), crewman, gamedata.status_rules)[0].armored)
    )


@pytest.mark.parametrize(("name", "beam"), [("Torid", True), ("Atomos", False)])
def test_beam_ramp_follows_the_scored_form(gamedata: GameData, name: str, beam: bool) -> None:
    """Continuous_Weapon:47-71: Torid is a beam only in Incarnon Form, Atomos only in its
    normal form (its Incarnon Form is Semi-Auto in the saved module). No gauge: the fight
    opens in the form, no normal-form lead-in (`timeline.cycle`)."""
    weapon = _weapon(gamedata, name)
    form = gamedata.incarnon_by_id[weapon.unique_name].model_copy(update={"gauge": None})
    lo = loadout(weapon, [], None, form)
    assert lo.form == "incarnon"
    events = timeline(lo, _enemy(gamedata, "Charger"), gamedata.status_rules)
    full = math.fsum(h.average_shot() for h in lo.shot(lo.body_bonuses()).hits)
    first = math.fsum(events[0].armored)
    if beam:
        assert first == pytest.approx(full * beam_ramp(0.2, events[0].time))
    else:
        assert first == pytest.approx(full)


def test_bow_slowed_past_minus_100_percent_still_fires(gamedata: GameData) -> None:
    """Review 2026-11-11: Lenz + Critical Delay + Vile Precision (x2 on bows) divided by
    zero; it fires at the 10x charge (saved Fire_Rate:29)."""
    lenz = _weapon(gamedata, "Lenz")
    mods = _mods(gamedata, "Amalgam Serration", "Critical Delay", "Vile Precision")
    result = combat(loadout(lenz, mods), gamedata.enemies, gamedata.factions, gamedata.status_rules)
    assert math.isfinite(result.score) and result.score > 0
    assert (
        timeline(loadout(lenz, mods), gamedata.enemies[0], gamedata.status_rules) == []
    )  # 1st shot at 12 s > cap


MOD_SETS = [  # each gun keeps the mods that fit it
    (),
    (
        "Serration",
        "Split Chamber",
        "Point Strike",
        "Vital Sense",
        "Hornet Strike",
        "Lethal Torrent",
    ),
    # Heat, Blast, Galvanized status bonus
    ("Hellfire", "Cryo Rounds", "Galvanized Aptitude", "Hammer Shot"),
    ("Primed Heated Charge", "Primed Convulsion", "Galvanized Shot", "Pistol Pestilence"),
    # Viral, Corrosive, bleed
    ("Infected Clip", "Malignant Force", "High Voltage", "Rifle Aptitude", "Pathogen Rounds"),
    # Bane (with and without a faction multiplier on the hit)
    ("Bane of Grineer", "Thermite Rounds", "Stormbringer", "Galvanized Chamber"),
    ("Primed Bane of Corpus", "Expel Grineer", "Heated Charge", "Jolt", "Galvanized Diffusion"),
]


def _fitting(data: GameData, weapon: Weapon, names: tuple[str, ...]) -> list[Mod]:
    fits = []
    for m in _mods(data, *names):
        try:
            loadout(weapon, [m])
        except BuildError:
            continue
        fits.append(m)
    return fits


@pytest.mark.parametrize("mods", MOD_SETS)
def test_early_stop_gives_the_full_timeline_outcomes(
    gamedata: GameData, mods: tuple[str, ...]
) -> None:
    """Early stop and Bane-neutral sharing change no outcome, not even in the last bit: every
    gun (beams, bows, snipers on heads, launchers, Incarnon forms), with the horizon guessed
    far too short (every retry), about right, and learnt from the evaluation before."""
    rules, factions = gamedata.status_rules, gamedata.factions
    enemies = [  # weaker copies die early: most outcomes then come from short timelines
        e.model_copy(update={"health": e.health * f, "shield": e.shield * f, "armor": e.armor * f})
        for f in (1.0, 0.1, 0.01)
        for e in gamedata.enemies
    ]
    for weapon in gamedata.weapons:
        incarnon = gamedata.incarnon_by_id.get(weapon.unique_name)
        lo = loadout(weapon, _fitting(gamedata, weapon, mods), None, incarnon)
        full = combat(lo, enemies, factions, rules)
        learnt = Horizon()
        for horizon in (Horizon(dict.fromkeys(_keys(enemies, lo), 0.01)), learnt, learnt):
            early = combat(lo, enemies, factions, rules, horizon)
            assert [r.outcome for r in early.enemies] == [r.outcome for r in full.enemies], (
                weapon.name
            )
            assert (early.score, early.factions) == (full.score, full.factions)


def _keys(enemies: list[Enemy], lo: Loadout) -> set[Group]:
    """Every timeline group `combat` can use for `lo` (no weakness element), Bane dropped or
    not."""
    keys = {group_key(lo, e) for e in enemies}
    return {(k, None) for k in keys | {Key(k.head, None) for k in keys}}


def test_faction_score_is_the_mean_cost(gamedata: GameData) -> None:
    """G156: a faction scores its enemies' mean cost, so the slowest kills weigh most; the
    factions combine by geometric mean."""
    lancer = _enemy(gamedata, "Lancer")
    other = next(e for e in gamedata.enemies if e.faction != lancer.faction)
    c = combat(
        loadout(_weapon(gamedata, "Rubico Prime"), []),
        [lancer],
        gamedata.factions,
        gamedata.status_rules,
    )
    one = replace(c.enemies[0], crowd=1.0)
    rows = [one, replace(one, crowd=9.0), replace(one, enemy=other, crowd=4.0)]
    scored = combined(rows, c.conditions)
    assert scored.factions[lancer.faction] == pytest.approx(5.0)
    assert scored.score == pytest.approx(math.sqrt(5.0 * 4.0))


def test_weakness_element_follows_each_faction(gamedata: GameData) -> None:
    """Sentient Incision: each faction's fight gets its own weakness element."""
    soma = _weapon(gamedata, "Soma Prime")
    adapting = Effects(
        support=Support.FULL, effects=[Effect(stat=Stat.WEAKNESS_ELEMENT, value=1.2)], unparsed=[]
    )
    lo = loadout(soma, [])
    rules = gamedata.status_rules
    plain = combat(lo, gamedata.enemies, gamedata.factions, rules)
    with_mod = replace(lo, named=[*lo.named, ("Test", adapting)])
    weak = combat(with_mod, gamedata.enemies, gamedata.factions, rules)
    assert all(weak.factions[f] <= plain.factions[f] for f in plain.factions)  # capped: equal
    assert weak.factions["Corpus"] < plain.factions["Corpus"]
    assert weak.score < plain.score

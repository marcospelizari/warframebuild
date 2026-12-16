import itertools
from dataclasses import replace

import pytest

from app.domain.mods.conditions import KillTimes
from app.domain.weapons.fire_rate import shot_times
from app.domain.weapons.headshot import Head
from app.gamedata.incarnon import Incarnon
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.fight.combat import group_key
from app.optimize.fight.conditions import resolve
from app.optimize.fight.crowd import crowd_combat
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.fight.timeline import Timeline
from app.optimize.fight.timeline.cycle import _NORMALS, cycle, normal_form
from app.pipeline import predict

PERKS = ["Paladin Virtue", "Hitman's Hoard"]  # both forms; normal form only


def _gun(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _form(data: GameData, gun: Weapon, **update: object) -> Incarnon:
    """`gun`'s Incarnon record with `update` (charges, gauge)."""
    return data.incarnon_by_id[gun.unique_name].model_copy(update=update)


def _incarnon(
    data: GameData,
    gun: Weapon,
    perks: tuple[str, ...] = (),
    mods: tuple[str, ...] = (),
    **update: object,
) -> Loadout:
    found = [predict.find_mod(data, gun, n) for n in mods]
    return loadout(gun, found, None, _form(data, gun, **update), perks, "incarnon")


def _start(lo: Loadout) -> Loadout:
    """`lo` at a fight's start: kill stacks at 0."""
    return replace(lo, kills_held=False)


def _reverted(lo: Loadout) -> Loadout:
    """`lo` in a fight that joins the cycle as the form reverts: its gauge empty, a lead-in."""
    whole = cycle(lo, resolve(lo, False), 60.0, None)
    assert whole is not None and whole.form
    return replace(lo, kill_times=KillTimes((), 1.0, whole.form[-1]))


def _timeline(data: GameData, lo: Loadout) -> Timeline:
    return Timeline(lo, resolve(lo, False), None, None, data.status_rules)


def test_normal_form_keeps_the_build_with_its_own_perks(gamedata: GameData) -> None:
    gun = _gun(gamedata, "Prisma Angstrum")
    inc = gamedata.incarnon_by_id[gun.unique_name]
    only = [
        p.model_copy(update={"form": "incarnon"}) if p.name == PERKS[0] else p for p in inc.perks
    ]
    lo = loadout(gun, [], None, inc.model_copy(update={"perks": only}), PERKS, "incarnon")
    normal = normal_form(lo)
    assert [n for n, _ in lo.named] == [PERKS[0]]
    assert [n for n, _ in normal.named] == [PERKS[1]]  # a form-only perk stops
    assert normal.form == "normal" and normal.parts == loadout(gun, [], form="normal").parts
    both = normal_form(_incarnon(gamedata, gun, tuple(PERKS)))
    assert [n for n, _ in both.named] == PERKS


def test_without_a_gauge_spent_charges_revert_for_good(gamedata: GameData) -> None:
    """Kunai with no fill count: 20 charges from the first shot, then the normal form
    (Laetum:42) with a full magazine (Incarnon:184), no delay, to the end."""
    lo = _incarnon(gamedata, _gun(gamedata, "Kunai"), gauge=None)
    tl = _timeline(gamedata, lo)
    assert tl.before is None and len(tl.times) == 20
    after = tl.after
    assert after is not None and after.before is tl and after.after is None
    assert isinstance(after.lo, Loadout) and after.lo.form == "normal"
    normal = resolve(normal_form(lo), False).shot
    first = shot_times(normal.firing, normal.rate_factor, 10.0)[0]
    assert after.times[0] == pytest.approx(tl.times[-1] + first)
    assert tl.last_shot == after.times[-1]
    assert max(e.time for e in tl.events()) > tl.times[-1]


def test_strun_prime_fills_its_gauge_in_two_shots(gamedata: GameData) -> None:
    """40 weakpoint hits (Strun_Incarnon_Genesis:14), a pellet each (:18): 25.2 pellets a
    shot with Galvanized Hell at 0 stacks, as in game (2 headshots)."""
    gun = _gun(gamedata, "Strun Prime")
    gauge = gamedata.incarnon_by_id[gun.unique_name].gauge
    assert gauge is not None and (gauge.hits, gauge.kind, gauge.per_pellet) == (
        40,
        "weakpoint",
        True,
    )
    lo = replace(_incarnon(gamedata, gun, mods=("Galvanized Hell",)), kills_held=False)
    normal = resolve(normal_form(lo), False).shot
    assert normal.hits[0].multishot == pytest.approx(25.2, abs=0.05)
    assert gauge.shots(normal.hits[0].multishot) == 2
    plan = cycle(lo, resolve(lo, False), 10.0, None)
    assert plan is not None and plan.fill == 2


def test_the_fight_cycles_lead_in_form_and_normal_form(gamedata: GameData) -> None:
    """Kunai, 4 weakpoint hits (Kunai_Incarnon_Genesis:14): normal shots fill the gauge, the
    transmute takes the normal reload (Strun_Incarnon_Genesis:19, :75), the form fires its
    charges (5 here), reverts at once with a full magazine and fills the gauge again."""
    lo = _reverted(_incarnon(gamedata, _gun(gamedata, "Kunai"), charges=5))
    res = resolve(lo, False)
    normal = resolve(normal_form(lo), False).shot
    gauge = lo.fired.gauge
    assert gauge is not None
    n = gauge.shots(normal.hits[0].multishot)
    plan = cycle(lo, res, 10.0, None)
    assert plan is not None and plan.lead_in is not None
    step = shot_times(normal.firing, normal.rate_factor, 10.0)
    assert plan.lead_in.times == pytest.approx(step[:n])
    switch = normal.firing.reload_time
    form = shot_times(res.shot.firing, res.shot.rate_factor, 10.0)
    assert plan.form[0] == pytest.approx(plan.lead_in.times[-1] + switch + form[0])
    assert len(plan.form) == 5
    back, again = plan.after[0], plan.after[1]
    assert back.lo is plan.lead_in.lo and len(back.times) == n  # the normal form
    assert back.times[0] == pytest.approx(plan.form[-1] + step[0])  # no delay on the revert
    assert again.lo is lo and again.times[0] == pytest.approx(back.times[-1] + switch + form[0])
    in_form = [s.lo is lo for s in plan.after]
    assert in_form == [False, True] * (len(in_form) // 2) + [False] * (len(in_form) % 2)
    tl = _timeline(gamedata, lo)
    chain = tl.chain()
    assert chain[0].lo == plan.lead_in.lo and chain[1] is tl
    assert [tuple(p.times) for p in chain] == [
        plan.lead_in.times,
        plan.form,
        *(s.times for s in plan.after),
    ]
    assert all(b.after is a and a.before is b for b, a in itertools.pairwise(chain))
    assert tl.last_shot == chain[-1].times[-1]


def test_a_fight_starts_in_the_form_with_full_charges(gamedata: GameData) -> None:
    """The gauge is filled, then the form played (owner, G174): the mission clock starts at
    the form's first charge, the normal form fills the gauge after the revert."""
    lo = _incarnon(gamedata, _gun(gamedata, "Kunai"), charges=5)
    res = resolve(lo, False)
    plan = cycle(lo, res, 10.0, None)
    assert plan is not None and plan.lead_in is None
    form = shot_times(res.shot.firing, res.shot.rate_factor, 10.0)
    assert plan.form == pytest.approx(tuple(form[:5]))
    gauge = lo.fired.gauge
    normal = resolve(normal_form(lo), False).shot
    assert gauge is not None and plan.after[0].lo is not lo
    assert len(plan.after[0].times) == gauge.shots(normal.hits[0].multishot)


def test_a_fight_cut_short_in_the_lead_in_never_transmutes(gamedata: GameData) -> None:
    lo = _reverted(_incarnon(gamedata, _gun(gamedata, "Strun Prime")))
    plan = cycle(lo, resolve(lo, False), 0.1, None)
    assert plan is not None and plan.form == () and plan.after == ()


def test_charges_that_last_the_fight_never_revert(gamedata: GameData) -> None:
    lo = _incarnon(gamedata, _gun(gamedata, "Prisma Angstrum"), gauge=None)
    assert _timeline(gamedata, lo).after is None


def test_the_target_keeps_the_procs_across_every_switch(gamedata: GameData) -> None:
    lo = _reverted(_incarnon(gamedata, _gun(gamedata, "Kunai"), charges=5))
    tl = _timeline(gamedata, lo)
    lead, after = tl.before, tl.after
    assert lead is not None and after is not None
    t0 = lead.times[-1]
    kind = max(lead.procs, key=lambda k: lead.stacks(k, t0))
    assert tl.stacks(kind, t0) >= lead.stacks(kind, t0) > 0
    t = after.times[0]
    assert after.stacks(kind, t) >= tl.stacks(kind, t) > 0


def test_the_normal_form_s_explosions_reach_the_crowd(gamedata: GameData) -> None:
    """Prisma Angstrum's Incarnon Form has no AoE part; its normal-form rockets explode on
    the enemies around, in the lead-in and after the revert; a fight from the form's start
    with charges that outlast it has none."""
    gun = _gun(gamedata, "Prisma Angstrum")
    for update, lead_in, area in (
        ({"gauge": None}, False, False),
        ({"gauge": None, "charges": 5}, False, True),
        ({}, False, False),
        ({}, True, True),
    ):
        lo = _incarnon(gamedata, gun, **update)
        lo = _reverted(lo) if lead_in else lo
        fights = crowd_combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
        assert any(r.crowd is not None for r in fights.enemies) is area


def test_the_heat_burn_and_sniper_combo_carry_on_across_switches(gamedata: GameData) -> None:
    """Heat procs of every stretch keep one burn from the first (Heat_Damage:66), so its
    strip holds; the combo counter is the gun's, kept while hits land (Sniper_Rifle:37)."""
    gun = _gun(gamedata, "Kunai")
    lo = _incarnon(gamedata, gun, mods=("Heated Charge", "Barrel Diffusion"), charges=5)
    tl = _timeline(gamedata, lo)
    tl.events()
    chain = tl.chain()
    assert len(chain) > 3 and {p.burns.starts[0] for p in chain if p.burns.starts} == {
        tl.burns.starts[0]
    }
    late = tl.times[-1] + tl.burns.life + 0.5  # the form's own burn has ended by then
    assert late < 10 and tl.debuffs_at(late).armor_kept < tl.debuffs_at(tl.times[0]).armor_kept
    combo = [p.combo_hits for p in chain]
    assert combo == sorted(combo) and combo[0] > 0


def test_normal_form_takes_a_mixed_perk_s_normal_lines(gamedata: GameData) -> None:
    """Strun Prime Brutal Edge: after the revert its +4% status replaces the form's +48%."""
    normal = normal_form(_incarnon(gamedata, _gun(gamedata, "Strun Prime"), ("Brutal Edge",)))
    (hit,) = normal.shot(normal.body_bonuses()).hits
    assert hit.status_chance == pytest.approx(0.0666667 + 0.04)
    assert hit.critical_chance == pytest.approx(0.24 + 0.04)


def test_kill_stacks_change_the_lead_in_shots(gamedata: GameData) -> None:
    """Galvanized Hell's kill stacks add pellets: with Blazing Barrel 25.6 at 0 stacks, 2
    shots; 40.2 at max stacks, 1 shot."""
    gun = _gun(gamedata, "Strun Prime")
    lo = _incarnon(gamedata, gun, ("Blazing Barrel",), mods=("Galvanized Hell",))
    held = cycle(lo, resolve(lo, False), 10.0, None)
    start = cycle(_start(lo), resolve(_start(lo), False), 10.0, None)
    assert held and start
    assert (held.fill, start.fill) == (1, 2)


def test_a_clumped_fight_joins_the_mission_s_cycle_at_its_start(gamedata: GameData) -> None:
    """One clock over the run (Strun_Incarnon_Genesis:24): a fight from run time s fires
    the shots of the cycle from s, at s modulo its period."""
    lo = _incarnon(gamedata, _gun(gamedata, "Kunai"), charges=5)
    whole = cycle(lo, resolve(lo, False), 30.0, None)
    assert whole and whole.lead_in is None and whole.period
    shots = [*whole.form, *(t for s in whole.after for t in s.times)]
    for s in (2.0, 2.0 + whole.period, 7.5):
        at = replace(lo, kill_times=KillTimes((), 1.0, s))
        plan = cycle(at, resolve(at, False), 10.0, None)
        assert plan is not None
        late = [*(plan.lead_in.times if plan.lead_in else ()), *plan.form]
        late += [t for x in plan.after for t in x.times]
        phase = s % whole.period
        want = [t - phase for t in shots if phase + 1e-9 < t <= phase + 10.0]
        assert late == pytest.approx(want)


def test_a_measured_transmute_replaces_the_reload(gamedata: GameData) -> None:
    """A gauge's measured `transmute_s` (Strun 2.0 s, reference/main_attack.json) is the switch
    into the form in place of the normal form's reload."""
    gun = _gun(gamedata, "Kunai")
    gauge = gamedata.incarnon_by_id[gun.unique_name].gauge
    assert gauge is not None
    measured = gauge.model_copy(update={"transmute_s": 0.3, "transmute_source": "test"})
    lo = _reverted(_incarnon(gamedata, gun, charges=5, gauge=measured))
    res = resolve(lo, False)
    plan = cycle(lo, res, 10.0, None)
    assert plan is not None and plan.lead_in is not None
    first = shot_times(res.shot.firing, res.shot.rate_factor, 10.0)[0]
    assert plan.form[0] == pytest.approx(plan.lead_in.times[-1] + 0.3 + first)


def test_weak_point_gauge_fills_on_heads_direct_gauge_on_the_body(gamedata: GameData) -> None:
    """The normal shots that fill a weak-point gauge hit heads (owner, 2026-12-06); Torid's
    gauge needs only hits (Torid_Incarnon_Genesis:14): its lead-in stays on the body."""
    head = Head(3.0, True)
    strun = _reverted(_incarnon(gamedata, _gun(gamedata, "Strun Prime")))
    assert strun.mark is None and strun.head_fill
    plan = cycle(strun, resolve(strun, False), 10.0, head)
    assert plan is not None and plan.lead_in is not None
    assert plan.lead_in.head == head and isinstance(plan.lead_in.lo, Loadout)
    assert plan.lead_in.lo.mark is not None
    torid = _reverted(_incarnon(gamedata, _gun(gamedata, "Torid")))
    assert not torid.head_fill
    plan = cycle(torid, resolve(torid, False), 10.0, head)
    assert plan is not None and plan.lead_in is not None and plan.lead_in.head is None
    enemy = next(e for e in gamedata.enemies if e.head)
    assert group_key(strun, enemy).head is not None
    assert group_key(torid, enemy).head is None
    assert resolve(strun, True) == resolve(strun, False)  # the form itself stays on the body


def test_the_normal_form_is_worked_out_once_per_build_and_aim(gamedata: GameData) -> None:
    """Kept for the same build (G168): each head keeps its own aim, and a cold start gives
    the same cycle."""
    strun = _reverted(_incarnon(gamedata, _gun(gamedata, "Strun Prime")))
    res = resolve(strun, False)
    heads = (Head(3.0, True), Head(2.0, False), None)
    warm = [cycle(strun, res, 10.0, h) for h in heads]
    cold = []
    for h in heads:
        _NORMALS.clear()
        cold.append(cycle(strun, res, 10.0, h))
    assert warm == cold
    assert [c.lead_in.head for c in warm if c and c.lead_in] == list(heads)

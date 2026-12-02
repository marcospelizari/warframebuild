import pytest

from app.domain.damage import element_bonuses
from app.domain.effects import DamageType as D
from app.domain.effects import FireRateBoost
from app.domain.elements import Part
from app.domain.status import (
    CrowdControl,
    Dot,
    DotProc,
    blast_bursts,
    blast_detonation,
    blast_hits,
    blast_live,
    blast_proc,
    boosted,
    chance_of_at_least_one,
    combined_chance,
    dot_events,
    dot_seed,
    dot_tick,
    dot_ticks,
    expected_procs,
    heat_ticks,
    no_proc_chance,
    proc_shares,
)
from app.domain.status_rules import StatusRules


def test_proc_shares_example() -> None:
    """Saved Status_Effect, Damage Distribution: 20/5/10/25/50 -> 18.18/4.55/9.09/22.73/45.45%."""
    shares = proc_shares({D.IMPACT: 20, D.PUNCTURE: 5, D.SLASH: 10, D.HEAT: 25, D.CORROSIVE: 50})
    assert shares[D.IMPACT] == pytest.approx(0.1818, abs=1e-4)
    assert shares[D.CORROSIVE] == pytest.approx(0.4545, abs=1e-4)


def test_expected_procs_with_forced() -> None:
    """Saved Status_Effect: average procs = multishot x (forced procs + status chance)."""
    procs = expected_procs(1.5, {D.HEAT: 0.5, D.IMPACT: 0.5}, [D.IMPACT, CrowdControl.KNOCKDOWN])
    assert procs == {D.HEAT: 0.75, D.IMPACT: 1.75, CrowdControl.KNOCKDOWN: 1.0}


def test_at_least_one_proc_above_100_percent() -> None:
    assert chance_of_at_least_one(0.4, 0.5) == pytest.approx(0.2)
    assert chance_of_at_least_one(1.5, 0.5) == pytest.approx(1 - 0.5 * (1 - 0.25))


@pytest.mark.parametrize(
    "chances,expected", [([0.3, 0.35], 0.545), ([0.3, 0.7], 0.79), ([0.3], 0.3)]
)
def test_hunter_munitions_and_internal_bleeding(chances: list[float], expected: float) -> None:
    """Saved Hunter_Munitions / Internal_Bleeding: drawn independently, one Slash at most:
    54.5% (fire rate >= 2.5) or 79% (below)."""
    assert combined_chance(chances) == pytest.approx(expected)


def test_internal_bleeding_threshold_is_strict() -> None:
    """Saved Internal_Bleeding: 'If the weapon's fire rate is exactly 2.5 it won't count'."""
    boost = FireRateBoost(below=2.5, factor=2)
    assert boosted(0.35, boost, 2.5) == 0.35
    assert boosted(0.35, boost, 2.4) == 0.7


@pytest.mark.parametrize(
    "seed,damage_type,element,faction,expected",
    [
        (40, D.HEAT, 0.6, 1.0, 32.8),  # Supra Vandal + Thermite Rounds
        (40, D.ELECTRICITY, 1.5, 1.0, 51.25),
        (40 * 1.55, D.TOXIN, 2.25, 1.55, 158.68),  # Primed Bane of Orokin
        (40, D.GAS, 0.0, 1.0, 20.5),
        (40 * 1.55, D.SLASH, 0.0, 1.55, 34.18),
        (40 + 80.0195389, D.HEAT, 0.6, 1.0, 96.8156357),  # two pooled Heat seeds
    ],
)
def test_dot_tick_examples(
    rules: StatusRules, seed: float, damage_type: D, element: float, faction: float, expected: float
) -> None:
    """Saved Damage/Calculation, Damage Over Time: (sum of seeds + 1) x C x M."""
    tick = dot_tick(_dot(rules, damage_type), seed, damage_type, element, faction)
    assert tick == pytest.approx(expected, abs=0.01)


def test_dot_seed_and_status_damage(rules: StatusRules) -> None:
    seed = dot_seed(100 * 2.65, 1.0, 1.3)
    assert dot_tick(
        _dot(rules, D.SLASH), seed, D.SLASH, faction=1.3, status_damage=0.9
    ) == pytest.approx((100 * 2.65 * 1.3 + 1) * 0.35 * 1.3 * 1.9)


def test_slash_ignores_element_bonus(rules: StatusRules) -> None:
    assert dot_tick(_dot(rules, D.SLASH), 40, D.SLASH, element_bonus=5.0) == pytest.approx(
        41 * 0.35
    )


def test_tick_counts(rules: StatusRules) -> None:
    """Saved Damage_over_Time + Status_Effect: 6 ticks base; Hunter Track 11.4 s -> 11."""

    def ticks(t: D, bonus: float) -> int:
        return dot_ticks(_dot(rules, t), rules.duration(t), bonus)

    assert ticks(D.SLASH, 0.0) == 6
    assert ticks(D.SLASH, 0.9) == 11
    assert ticks(D.ELECTRICITY, 0.0) == 6
    assert ticks(D.GAS, 0.9) == 12


def test_dot_element_bonus_is_per_literal_type() -> None:
    """Saved Damage_over_Time: Gas DoT is not buffed by its Heat + Toxin mods."""
    mods = [Part(D.HEAT, 0.9), Part(D.TOXIN, 0.9), Part(D.GAS, 0.6)]
    assert element_bonuses(mods) == {D.HEAT: 0.9, D.TOXIN: 0.9, D.GAS: 0.6}


def test_blast_proc_per_the_blast_page(rules: StatusRules) -> None:
    """Blast_Damage:30-44: 0.3 x modded base (faction in it) x crit/body part x faction again
    x (1 + status damage); at least 1 (Calculation:644)."""
    assert blast_proc(rules.blast, 100, 2.0 * 1.3, 1.3, 0.5) == pytest.approx(
        0.3 * 100 * 2.6 * 1.3 * 1.5
    )
    assert blast_proc(rules.blast, 2, 1.0) == 1.0
    # On other enemies only: 300% base per stack = 10x a 30% stack hit (Blast_Damage:23).
    assert blast_detonation(rules.blast, [30] * 10) == 3000


def test_blast_stacks_hit_after_their_fuse() -> None:
    hits = blast_hits([(0.0, 1.0, 30.0), (1.0, 1.0, 30.0)], fuse=1.5, cap=10)
    assert hits == [(1.5, 30.0), (2.5, 30.0)]
    longer = blast_hits([(0.0, 1.0, 30.0)], fuse=1.5 * 2, cap=10)  # +100% status duration
    assert longer == [(3.0, 30.0)]


def test_ten_blast_stacks_hit_the_target_at_once_for_their_own_damage() -> None:
    """Blast_Damage:21, :23, :59: 10 hits of 30% at once; the 3x burst is not on the target."""
    stacks = [(0.1 * i, 1.0, 30.0) for i in range(10)]
    [(at, damage)] = blast_hits(stacks, fuse=1.5, cap=10)
    assert at == pytest.approx(0.9) and damage == pytest.approx(300.0)  # not 3 x 300
    [(at, damage)] = blast_hits([(0.0, 0.6, 30.0)], fuse=1.5, cap=10)
    assert at == 1.5 and damage == pytest.approx(18.0)  # expected stacks below one


def test_heat_pools_into_one_tick_that_grows_with_refreshed_stacks() -> None:
    """Heat_Damage:66: one tick per second from 1 s after the first proc; each proc adds its
    seed and refreshes all; the +1 counts once (Damage/Calculation: Heat example)."""
    procs = [(0.5, 40.0, 1.0), (1.6, 80.0, 1.0)]
    ticks = heat_ticks(procs, 0.5 * 1.6, life=6.0, refreshed=True, until=10.0, first_tick_s=1.0)
    assert ticks[0] == pytest.approx((1.5, (40 + 1) * 0.8))  # the second proc lands later
    assert ticks[1] == pytest.approx((2.5, (40 + 80 + 1) * 0.8))  # 96.8, the page's example
    assert ticks[-1][0] == pytest.approx(7.5)  # the burn ends 6 s after the last proc


def test_heat_without_refresh_drops_old_stacks() -> None:
    procs = [(0.0, 10.0, 1.0), (5.0, 10.0, 1.0)]
    ticks = dict(heat_ticks(procs, 1.0, life=2.0, refreshed=False, until=10.0, first_tick_s=1.0))
    assert ticks[1.0] == pytest.approx(11.0)
    assert 3.0 not in ticks  # first burn over, second not yet
    assert ticks[6.0] == pytest.approx(11.0)


def test_heat_expected_procs_below_one_scale_the_plus_one() -> None:
    ticks = heat_ticks(
        [(0.0, 4.0, 0.25)], 1.0, life=6.0, refreshed=True, until=2.0, first_tick_s=1.0
    )
    assert ticks[0] == pytest.approx((1.0, 4.0 + 0.25))


def _proc(t: float, seed: float, factor: float, p: float = 1.0, ticks: int = 6) -> DotProc:
    return (t, p * seed * factor, p, p * factor, ticks)


def test_gas_nine_consolidated_stacks_add_one_once() -> None:
    """Calculation:631: six crit seeds of 80.0195389 and three of 40 on one Gas tick:
    (6 x 80.0195389 + 3 x 40 + 1) x 0.5 = 300.558594; the +1 once, not once per stack."""
    procs = [_proc(i * 0.1, 80.0195389, 0.5) for i in range(6)]
    procs += [_proc(0.6 + i * 0.1, 40.0, 0.5) for i in range(3)]
    ticks = dot_events(procs, 0.0, 1e-6, shared=True, one_clock=True)
    assert ticks[1] == pytest.approx((1.0, 300.558594))  # every stack ticks on the cloud's clock
    assert ticks[0] == pytest.approx((0.0, (80.0195389 + 1) * 0.5))  # only the first had landed
    assert len(ticks) == 7  # the last stack's 6 ticks end at 6 s


def test_electricity_same_pulse_is_one_number() -> None:
    """Calculation:633: same-pulse seeds 40 and 80.0195389, +150%: (40 + 80.0195389 + 1) x 0.5
    x 2.5 = 151.274429; instances keep their own timers, so a later one ticks on its own."""
    factor = 0.5 * 2.5
    procs = [_proc(0.0, 40.0, factor), _proc(0.0, 80.0195389, factor), _proc(0.5, 40.0, factor)]
    ticks = dict(dot_events(procs, 0.0, 1e-6, shared=True, one_clock=False))
    assert ticks[0.0] == pytest.approx(151.274429)
    assert ticks[0.5] == pytest.approx(51.25)  # Calculation:627, the one-seed example
    assert len(ticks) == 12


def test_slash_stacks_tick_apart_each_with_its_plus_one() -> None:
    """Calculation:634: Slash seeds 40 and 80.0195389 -> 14.35 and 28.3568382 apart."""
    procs = [_proc(0.0, 40.0, 0.35, ticks=1), _proc(0.0, 80.0195389, 0.35, ticks=1)]
    ticks = dot_events(procs, 1.0, 1e-6, shared=False, one_clock=False)
    assert sorted(v for _, v in ticks) == pytest.approx([14.35, 28.3568382])
    assert {t for t, _ in ticks} == {1.0}


def test_shared_tick_plus_one_scales_below_one_expected_proc() -> None:
    procs = [_proc(0.0, 40.0, 0.5, p=0.25), _proc(0.0, 40.0, 0.5, p=0.25)]
    [(_, v), *_] = dot_events(procs, 0.0, 1e-6, shared=True, one_clock=False)
    assert v == pytest.approx((0.5 * 40 + 0.5) * 0.5)  # as two separate procs below one
    procs = [_proc(0.0, 40.0, 0.5, p=1.5), _proc(0.0, 40.0, 0.5, p=1.5)]
    [(_, v), *_] = dot_events(procs, 0.0, 1e-6, shared=True, one_clock=False)
    assert v == pytest.approx((3 * 40 + 1) * 0.5)  # three expected procs, one +1


def test_gas_cloud_clock_restarts_after_it_ends() -> None:
    procs = [_proc(0.0, 10.0, 1.0, ticks=2), _proc(0.4, 10.0, 1.0, ticks=2)]
    procs.append(_proc(5.3, 10.0, 1.0, ticks=2))
    ticks = dict(dot_events(procs, 0.0, 1e-6, shared=True, one_clock=True))
    assert ticks == pytest.approx({0.0: 11.0, 1.0: 21.0, 2.0: 11.0, 5.3: 11.0, 6.3: 11.0})


def _dot(rules: StatusRules, t: D) -> Dot:
    dot = rules.dot(t)
    assert dot is not None
    return dot


def test_no_proc_chance_is_every_projectile_missing() -> None:
    """Three projectiles, 1.2 expected procs in all: each misses with 0.6."""
    assert no_proc_chance(1.2, 3, status_chance=0.8, share=0.5) == pytest.approx(0.6**3)
    assert no_proc_chance(0.4, 1, status_chance=0.4, share=1.0) == pytest.approx(0.6)
    assert no_proc_chance(2.0, 1, status_chance=0.0, share=0.0) == 0.0  # a forced proc
    assert no_proc_chance(0.0, 3, status_chance=0.5, share=0.0) == 1.0


def test_no_proc_chance_above_100_percent_status_draws_twice() -> None:
    """150% status, half the damage of the type: 0.75 expected procs, but the projectile
    draws once for sure and once at 50%, so it misses with 0.5 x 0.75 (not 0.25)."""
    miss = no_proc_chance(0.75, 1, status_chance=1.5, share=0.5)
    assert miss == pytest.approx(1 - chance_of_at_least_one(1.5, 0.5))
    assert miss == pytest.approx(0.5 * 0.75)


def test_blast_bursts_only_at_the_cap() -> None:
    """Stacks that run out their fuse deal no radial damage; at the cap all detonate together
    (Blast_Damage:23, :46)."""
    stacks = [(0.0, 4.0, 10.0), (1.0, 4.0, 10.0), (2.0, 4.0, 10.0), (5.0, 1.0, 10.0)]
    assert blast_bursts(stacks, 1.5, 10) == []  # the first runs out before the third lands
    assert blast_bursts(stacks, 3.0, 10) == [(2.0, 120.0)]


def test_blast_live_counts_the_killing_hit() -> None:
    """Stacks live at the kill detonate, the killing hit's own included (Blast_Damage:65)."""
    stacks = [(0.0, 1.0, 10.0), (1.0, 1.0, 20.0), (2.0, 1.0, 30.0)]
    assert blast_live(stacks, 1.5, 10, 2.0) == pytest.approx(50.0)
    assert blast_live(stacks, 1.5, 10, 1.9) == pytest.approx(20.0)
    assert blast_live(stacks, 1.5, 2, 1.0) == 0.0  # detonated at the cap


def test_blast_stacks_of_two_forms_count_together_each_with_its_fuse() -> None:
    """An Incarnon Form's live stacks join the normal form's toward the cap (Blast_Damage:23);
    each stack runs out on its own fuse."""
    form = [(0.1 * i, 1.0, 10.0) for i in range(6)]
    normal = [(0.6 + 0.1 * i, 1.0, 20.0) for i in range(4)]
    [(at, damage)] = blast_hits(form + normal, [3.0] * 6 + [1.5] * 4, cap=10)
    assert at == pytest.approx(0.9) and damage == pytest.approx(6 * 10 + 4 * 20)
    short = blast_hits([(0.0, 1.0, 10.0), (0.5, 1.0, 20.0)], [3.0, 1.0], cap=10)
    assert sorted(short) == [(1.5, 20.0), (3.0, 10.0)]  # the later stack ends first
    assert blast_live([(0.0, 1.0, 10.0), (0.5, 1.0, 20.0)], [3.0, 1.0], 10, 2.0) == 10.0

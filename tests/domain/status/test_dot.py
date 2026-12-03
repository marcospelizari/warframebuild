import pytest

from app.domain.damage.composition import element_bonuses
from app.domain.damage.damage_type import DamageType as D
from app.domain.damage.elements import Part
from app.domain.status.dot import (
    Dot,
    DotProc,
    HeatProc,
    dot_events,
    dot_seed,
    dot_tick,
    dot_ticks,
    heat_ticks,
)
from app.domain.status.rules import StatusRules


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


def test_heat_pools_into_one_tick_that_grows_with_refreshed_stacks() -> None:
    """Heat_Damage:66: one tick per second from 1 s after the first proc; each proc adds its
    seed and refreshes all; the +1 counts once (Damage/Calculation: Heat example)."""
    procs = [HeatProc(0.5, 40.0, 1.0), HeatProc(1.6, 80.0, 1.0)]
    ticks = heat_ticks(procs, 0.5 * 1.6, life=6.0, refreshed=True, until=10.0, first_tick_s=1.0)
    assert ticks[0] == pytest.approx((1.5, (40 + 1) * 0.8))  # the second proc lands later
    assert ticks[1] == pytest.approx((2.5, (40 + 80 + 1) * 0.8))  # 96.8, the page's example
    assert ticks[-1][0] == pytest.approx(7.5)  # the burn ends 6 s after the last proc


def test_heat_without_refresh_drops_old_stacks() -> None:
    procs = [HeatProc(0.0, 10.0, 1.0), HeatProc(5.0, 10.0, 1.0)]
    ticks = dict(heat_ticks(procs, 1.0, life=2.0, refreshed=False, until=10.0, first_tick_s=1.0))
    assert ticks[1.0] == pytest.approx(11.0)
    assert 3.0 not in ticks  # first burn over, second not yet
    assert ticks[6.0] == pytest.approx(11.0)


def test_heat_expected_procs_below_one_scale_the_plus_one() -> None:
    ticks = heat_ticks(
        [HeatProc(0.0, 4.0, 0.25)], 1.0, life=6.0, refreshed=True, until=2.0, first_tick_s=1.0
    )
    assert ticks[0] == pytest.approx((1.0, 4.0 + 0.25))


def _proc(t: float, seed: float, factor: float, p: float = 1.0, ticks: int = 6) -> DotProc:
    return DotProc(t, p * seed * factor, p, p * factor, ticks)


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

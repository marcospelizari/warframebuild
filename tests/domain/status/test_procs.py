import pytest

from app.domain.damage.damage_type import DamageType as D
from app.domain.mods.effects import FireRateBoost
from app.domain.status.procs import (
    CrowdControl,
    boosted,
    chance_of_at_least_one,
    combined_chance,
    expected_procs,
    no_proc_chance,
    proc_shares,
)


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

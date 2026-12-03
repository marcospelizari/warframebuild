import pytest

from app.domain.damage.damage_type import DamageType as D
from app.domain.status.debuffs import armor_kept, status_vulnerability
from app.domain.status.rules import StatusRules


def test_status_stacks_per_the_pages(rules: StatusRules) -> None:
    corrosive = rules.stacking(D.CORROSIVE)
    assert corrosive.value(1) == pytest.approx(0.26)
    assert corrosive.value(10) == pytest.approx(0.80)
    assert corrosive.value(25) == pytest.approx(0.80)
    assert corrosive.value(0.5) == pytest.approx(0.13)
    assert 1 + rules.stacking(D.VIRAL).value(10) == pytest.approx(4.25)  # +325%
    assert rules.stacking(D.PUNCTURE).value(5) == pytest.approx(0.25)
    assert rules.stacking(D.COLD).value(9) == pytest.approx(0.5)
    assert rules.stacking(D.COLD).value(10) == pytest.approx(0.5)  # freeze not modelled


def test_heat_strip_steps_and_strips_multiply(rules: StatusRules) -> None:
    """Heat_Damage:79, :85: 15%, 30%, 40%, 50% at 0.5, 1, 1.5, 2 s after the first proc."""
    heat = rules.heat_strip
    assert heat.strip(0.2, 0) == 0.0
    assert heat.strip(0.5, 0) == 0.15
    assert heat.strip(1.2, 0) == 0.30
    assert heat.strip(1.9, 0) == 0.40
    assert heat.strip(2.0, 0) == 0.50
    assert heat.strip(5, 0) == 0.50
    assert heat.strip(0.7, 1.0) == 0.0  # steps every 1 s with +100% duration
    assert heat.strip(3.9, 1.0) == 0.40  # full strip only at 4 s
    assert armor_kept(rules.stacking(D.CORROSIVE), 10, 0.5) == pytest.approx(0.2 * 0.5)


def test_cap_bonus_counts_one_more_stack(rules: StatusRules) -> None:
    puncture = rules.with_extra_stacks({D.PUNCTURE: 1}).stacking(D.PUNCTURE)
    assert puncture.cap == 6
    assert puncture.value(6) == pytest.approx(0.30)
    assert rules.stacking(D.PUNCTURE).cap == 5  # the shared rules are unchanged


def test_heat_armor_returns_after_the_burn(rules: StatusRules) -> None:
    """Heat_Damage:81: after the proc ends, 50%, 40%, 30%, 15%, 0% every 1.5 s."""
    heat = rules.heat_strip
    assert [heat.after_burn(0.50, s) for s in (0, 1.4, 1.5, 3.0, 4.5, 6.0, 9.0)] == [
        0.50,
        0.50,
        0.40,
        0.30,
        0.15,
        0.0,
        0.0,
    ]
    assert heat.after_burn(0.30, 1.5) == 0.15  # a burn that ended before the full strip
    assert heat.after_burn(0.0, 0.0) == 0.0


def test_tau_stacks_multiply_status_chance(rules: StatusRules) -> None:
    """Tau_Damage:15: 210% status chance on 5 stacks hits with 315%, on 10 stacks 420%."""
    tau = rules.stacking(D.TAU)
    assert 2.1 * status_vulnerability(tau, 5) == pytest.approx(3.15)
    assert 2.1 * status_vulnerability(tau, 10) == pytest.approx(4.2)
    assert status_vulnerability(tau, 14) == pytest.approx(2.0)  # capped at 10 (Tau_Damage:13)

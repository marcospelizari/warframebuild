import random

import pytest

from app.domain.mods.conditions import (
    NO_KILLS,
    FightState,
    KillTimes,
    StackTimers,
    applies,
    first_shot_share,
    ramp_stacks,
    reload_uptime,
    single_target_kept,
    steady_stacks,
    value_at,
)
from app.domain.mods.effects import Effect, Operation, Stat, Trigger, When


def test_stacks_hold_at_max_when_triggers_outpace_the_timeout() -> None:
    """Primary_Merciless:36: a timeout drops one stack and resets the duration, so a trigger
    at least once per duration never loses one."""
    assert steady_stacks(0.25, 4.0, 12) == 12
    assert steady_stacks(3.0, 12.0, 40) == 40


def test_slower_triggers_hold_a_share_of_one_stack() -> None:
    assert steady_stacks(0.1, 4.0, 12) == pytest.approx(0.4)
    assert steady_stacks(0.0, 4.0, 12) == 0
    assert steady_stacks(1.0, 4.0, 12, chance=0.1) == pytest.approx(0.4)


def test_buff_without_duration_stays_at_max() -> None:
    assert steady_stacks(0.01, None, 3) == 3


def test_reload_buff_uptime() -> None:
    """+fire rate for 9 s after a reload, reloading every 12 s: up 75% of the time."""
    assert reload_uptime(9.0, 12.0) == pytest.approx(0.75)
    assert reload_uptime(9.0, 4.0) == 1
    assert reload_uptime(9.0, None) == 0  # the gun never reloads


def test_first_shot_share() -> None:
    assert first_shot_share(5) == pytest.approx(0.2)
    assert first_shot_share(1) == 1
    assert first_shot_share(None) == 0


def test_value_at_stacks() -> None:
    assert value_at(0.3, Operation.STACKING_MULTIPLY, 12) == pytest.approx(3.6)
    # Primed Chamber x2 on one shot in five = x1.2 on average.
    assert value_at(2.0, Operation.MULTIPLY, 0.2) == pytest.approx(1.2)


def test_single_target_drops_only_flagged_kill_stacks() -> None:
    """G100: effects flagged `when.single_target` false (Galvanized kill stacks, set by
    reference/overrides.json); never always-on ones, never unflagged kill stacks."""
    flagged = Effect(
        stat=Stat.MULTISHOT, value=0.3, when=When(trigger=Trigger.ON_KILL, single_target=False)
    )
    on_kill = Effect(stat=Stat.MULTISHOT, value=0.3, when=When(trigger=Trigger.ON_KILL))
    always = Effect(stat=Stat.MULTISHOT, value=0.8)
    assert not single_target_kept(flagged)
    assert single_target_kept(on_kill)
    assert single_target_kept(always)
    with pytest.raises(ValueError, match="single_target false only on kill triggers"):
        When(single_target=False)


def test_applies_by_trigger_aiming_and_target() -> None:
    aimed = Effect(stat=Stat.DAMAGE, value=0.3, when=When(while_aiming=True))
    on_kill = Effect(stat=Stat.DAMAGE, value=0.3, when=When(trigger=Trigger.ON_KILL))
    on_hit = Effect(stat=Stat.DAMAGE, value=0.3, when=When(trigger=Trigger.ON_HIT))
    frozen = When(target_cold_stacks=10)
    assert not applies(aimed, FightState()) and applies(aimed, FightState(aiming=True))
    assert applies(on_kill, FightState(full=frozenset({Trigger.ON_KILL})))
    assert not applies(on_kill, FightState(rated=frozenset({Trigger.ON_HIT})))
    assert applies(on_hit, FightState(rated=frozenset({Trigger.ON_HIT})))
    assert applies(frozen, FightState())  # target unknown before the timeline
    assert not applies(frozen, FightState(cold_stacks=9.5))
    assert applies(frozen, FightState(cold_stacks=10 - 1e-12))


def test_ramp_stacks_play_each_timer_out() -> None:
    """A kill adds a stack and resets the timer; a timeout drops one and resets it."""
    assert ramp_stacks([(0.0, 1.0)], 4.0, 12, 10.0) == pytest.approx(0.4)
    assert ramp_stacks([(0.0, 1.0), (2.0, 1.0)], 4.0, 12, 10.0) == pytest.approx(1.4)
    assert ramp_stacks([(0.0, 20.0)], None, 12, 5.0) == pytest.approx(12.0)  # capped
    assert ramp_stacks([(0.0, 1.0)], 4.0, 12, 10.0, chance=0.5) == pytest.approx(0.2)


def test_ramp_stacks_read_from_the_window_start() -> None:
    """Kills before the window still count: 4 stacks at 0, one lost at 4 s, so 3 over
    4-8 s; a kill at the window's end adds nothing to it."""
    assert ramp_stacks([(0.0, 4.0)], 4.0, 12, 4.0, start_s=4.0) == pytest.approx(3.0)
    assert ramp_stacks([(3.0, 1.0)], 4.0, 12, 3.0) == 0.0
    assert KillTimes(((0.0, 4.0),), 4.0, 4.0).stacks(4.0, 12) == pytest.approx(3.0)
    assert NO_KILLS.stacks(4.0, 12) == 0.0


@pytest.mark.parametrize("duration_s", [0.5, 4.0, 20.0, None])
def test_saved_stack_timers_give_the_full_replay_exactly(duration_s: float | None) -> None:
    """A growing kill list read with saved timers (`kill_stacks.clumped`) gives the same
    floats as replaying every kill, from the clump's start and from the window start."""
    rng = random.Random(7)
    timers, now = StackTimers(), 0.0
    kills: list[tuple[float, float]] = []
    for _ in range(200):
        start, window = rng.choice([(now, rng.uniform(0.1, 6.0)), (0.0, max(now, 1.0))])
        for head in (False, True):
            saved = KillTimes(tuple(kills), window, start, tuple(kills), timers)
            plain = KillTimes(tuple(kills), window, start, tuple(kills))
            for top, chance in ((12, 1.0), (2, 0.5)):
                args = (duration_s, top, chance, head)
                assert saved.stacks(*args) == plain.stacks(*args)
        now += rng.uniform(0.05, 5.0)
        kills.append((now, rng.choice([1.0, 0.4, 3.0])))

import pytest

from app.optimize.fight.timeline.heat_burn import (
    Burns,
    HeatHit,
    HeatHits,
    burns,
    burns_by_shot,
    joined,
    pooled_ticks,
)


def test_a_reverted_form_keeps_the_heat_burn_going() -> None:
    """Every Heat proc refreshes all stacks (Heat_Damage:66), the longest duration is used
    (:72): the normal form's procs carry on the form's burn from its start."""
    form = Burns(False, [1.0], 5.0, 6.0, 1.0)
    normal = Burns(False, [], 10.0, 4.0, 1.5, 5.2)  # its own procs reach one only later
    assert joined(form, normal) == Burns(False, [1.0], 10.0, 6.0, 1.5)
    late = Burns(False, [12.0], 15.0, 4.0, 1.0, 11.5)  # the form's burn is out by then
    assert joined(form, late) is late
    assert joined(Burns(True, [1.0], 5.0, 6.0, 1.0), normal) is normal


def test_one_pooled_heat_tick_over_both_forms() -> None:
    """One tick a second over both forms' procs, the first proc's tick factor (Heat_Damage:66,
    :67): the +1 counts once."""
    form = HeatHits([HeatHit(0.5, 1.0, 1.0, 2.0), HeatHit(1.0, 1.0, 1.0, 2.0)], [0.5, 1.0], 6.0)
    normal = HeatHits([HeatHit(1.5, 2.0, 1.0, 3.0), HeatHit(2.0, 2.0, 1.0, 3.0)], [1.5, 2.0], 6.0)
    ticks = dict(pooled_ticks([form, normal], 1.0, 10.0))
    assert ticks[2.5] == pytest.approx((1 + 1 + 2 + 2 + 1) * 2.0)  # every proc live, +1 once
    alone = dict(pooled_ticks([form], 1.0, 10.0))
    assert ticks[1.5] == alone[1.5]


def test_burns_by_shot_start_once_the_shots_add_heat() -> None:
    """Split procs (Primary Debilitate) add Heat from a later shot on."""
    times = [0.1 * i for i in range(10)]
    same = burns(times, 0.4, 6.0, 1.0)
    assert burns_by_shot(times, [0.4] * 10, 6.0, 1.0) == same
    late = burns_by_shot(times, [0.0] * 4 + [0.5] * 6, 6.0, 1.0)
    assert (late.sparse, late.starts, late.first) == (False, [times[5]], times[4])
    assert burns_by_shot(times, [0.0] * 10, 6.0, 1.0).starts == []

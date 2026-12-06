import math

import pytest

from app.domain.enemies.crowd import (
    MAX_PRIMED,
    Footprint,
    crowd_cost,
    disc_area,
    enemies_in,
    enemies_within,
    kept_share,
    ring_falloff,
    ring_neighbours,
)
from app.domain.weapons.melee import disc_falloff_average


def test_falloff_over_the_whole_disc_matches_the_linear_disc_average() -> None:
    # 40% reduction at the edge: (1 + 2 x 0.6) / 3
    assert ring_falloff(0.0, 3.6, 0.4, 0.0, 3.6) == pytest.approx(disc_falloff_average(0.6))


def test_falloff_is_full_before_its_start_and_none_past_the_blast() -> None:
    assert ring_falloff(2.0, 4.0, 0.5, 0.0, 2.0) == pytest.approx(1.0)
    assert ring_falloff(2.0, 4.0, 0.5, 4.0, 5.0) == 0.0
    # a 1 m blast with no falloff covers a quarter of the 2 m disc
    assert ring_falloff(1.0, 1.0, 0.0, 0.0, 2.0) == pytest.approx(0.25)


def test_falloff_rings_add_up_to_the_disc() -> None:
    whole = ring_falloff(0.0, 5.0, 0.3, 0.0, 5.0) * 25
    parts = ring_falloff(0.0, 5.0, 0.3, 0.0, 3.0) * 9 + ring_falloff(0.0, 5.0, 0.3, 3.0, 5.0) * 16
    assert parts == pytest.approx(whole)


def test_crowd_cost_adds_kill_rates() -> None:
    assert crowd_cost(2.0, []) == pytest.approx(2.0)
    assert crowd_cost(2.0, [(2.0, 4.0)]) == pytest.approx(1.0)  # 0.5 + 2 x 0.25 kills/s
    assert crowd_cost(2.0, [(0.0, 1.0)]) == pytest.approx(2.0)


def test_a_group_killed_before_the_target_counts_once_per_target_fight() -> None:
    # PLAN G128: ring of 8.8 cleared at 0.157 s, target fight 2.0 s: 9.8 kills per 2.0 s
    assert crowd_cost(2.0, [(8.8, 0.157)]) == pytest.approx(2.0 / 9.8)


def test_kept_share_caps_live_instances() -> None:
    assert kept_share(4.0, 10) == 1.0
    assert kept_share(20.0, 10) == pytest.approx(0.5)


def test_ring_neighbours_count_the_target_first_inside_the_reach() -> None:
    """2.5 neighbours in reach: an enemy inside it has the target and 1.5 around it; one
    outside has 2.5; both spread over the rings by their share of the 4 enemies around."""
    out = ring_neighbours(2.5, [1.0, 3.0], 4.0, [True, False])
    assert out == [[0.375, 1.125], [0.625, 1.875]]
    assert ring_neighbours(0.5, [1.0], 1.0, [True]) == [[0.0]]  # the target is its only one


def test_enemies_hit_stay_between_one_and_the_cap() -> None:
    assert enemies_in(disc_area(2.5) / 2, 1 / 8) == pytest.approx(math.pi * 6.25 / 16)
    assert enemies_in(disc_area(0.5) / 2, 1 / 8) == 1.0
    assert enemies_within(7, 1 / 8) == MAX_PRIMED
    assert enemies_within(4) == enemies_in(disc_area(4))


def test_a_footprint_shares_its_falloff_over_a_ring() -> None:
    f = Footprint(2.0, 4.0, 0.5)
    assert f.share(0.0, 2.0) == pytest.approx(1.0)
    assert f.share(1.0, 3.0) == ring_falloff(2.0, 4.0, 0.5, 1.0, 3.0)
    assert f.share(4.0, 5.0) == 0.0

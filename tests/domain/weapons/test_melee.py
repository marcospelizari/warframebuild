import math

import pytest

from app.domain.weapons.melee import (
    combo_multiplier,
    disc_area,
    disc_falloff_average,
    enemies_hit,
    follow_through_total,
    slam_combo,
    swing_area,
)


@pytest.mark.parametrize(
    ("points", "multiplier"),
    [(0, 1.0), (19, 1.0), (20, 2.0), (39.9, 2.0), (40, 3.0), (200, 11.0), (220, 12.0), (500, 12.0)],
)
def test_combo_multiplier_follows_the_combo_table(points: float, multiplier: float) -> None:
    """2x at 20 hits, +1x per 20, 12x from 220 (Melee_Combo:59-92)."""
    assert combo_multiplier(points, 20, 12) == multiplier


@pytest.mark.parametrize(
    ("initial", "efficiency", "points", "multiplier"),
    [(90, 0.0, 40, 3.0), (90, 0.5, 80, 5.0), (30, 0.5, 30, 2.0), (0, 0.0, 0, 1.0)],
)
def test_slam_combo_steady_state(
    initial: float, efficiency: float, points: float, multiplier: float
) -> None:
    """c = min(IC, 40 x cycle / (1 - e)) at 1 s per slam (Melee_Combo:135, :192)."""
    c = slam_combo(initial, efficiency, 40, 1.0)
    assert c == pytest.approx(points)
    assert combo_multiplier(c, 20, 12) == multiplier
    # The fixed point of c -> min(IC, e x c + 40 x cycle), reached from a full combo.
    x = float(initial)
    for _ in range(200):
        x = min(initial, efficiency * x + 40 * 1.0)
    assert x == pytest.approx(c)


def test_slam_combo_rejects_full_efficiency() -> None:
    with pytest.raises(ValueError, match="efficiency"):
        slam_combo(90, 1.0, 40, 1.0)


def test_follow_through_closed_form_matches_the_skana_example() -> None:
    """Skana, FT 0.6, 3 enemies: 1 + 0.6 + 0.36 = 1.96 (Melee:835)."""
    assert follow_through_total(0.6, 3) == pytest.approx(1.96)
    assert follow_through_total(0.6, 1) == pytest.approx(1.0)
    assert follow_through_total(1.0, 4.5) == 4.5
    assert follow_through_total(0.6, 1000) == pytest.approx(2.5)  # 1 / (1 - FT), Melee:837


def test_enemies_hit_stays_between_one_and_the_cap() -> None:
    assert enemies_hit(1 / 8, swing_area(2.5), 12) == pytest.approx(math.pi * 6.25 / 16)
    assert enemies_hit(1 / 8, swing_area(0.5), 12) == 1.0
    assert enemies_hit(1 / 8, disc_area(7), 12) == 12.0
    assert disc_area(4) == pytest.approx(2 * swing_area(4))


def test_disc_falloff_average_is_0_8_for_a_70_percent_edge() -> None:
    assert disc_falloff_average(0.7) == pytest.approx(0.8)
    # Midpoint rule over rings: share weighted by ring area 2 pi r dr / (pi R²).
    steps = 10_000
    total = sum((1 - 0.3 * (i + 0.5) / steps) * 2 * (i + 0.5) / steps / steps for i in range(steps))
    assert total == pytest.approx(0.8, rel=1e-6)

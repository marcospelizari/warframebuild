import pytest

from app.domain.weapons.kinds import FillKind
from app.gamedata.incarnon import Gauge


@pytest.mark.parametrize(
    ("hits", "per_pellet", "multishot", "shots"),
    [
        (40, True, 25.2, 2),  # Strun Prime in game: 2 headshots (Strun_Incarnon_Genesis:14)
        (40, True, 40.0, 1),
        (40, True, 40.1775, 1),
        (30, False, 6.0, 30),  # Stug: Multishot gives no charge (Stug_Incarnon_Genesis:19)
        (4, True, 1.0, 4),
    ],
)
def test_shots_that_fill_the_gauge(
    hits: int, per_pellet: bool, multishot: float, shots: int
) -> None:
    g = Gauge(hits=hits, kind=FillKind.WEAKPOINT, per_pellet=per_pellet, source="X:1")
    assert g.shots(multishot) == shots

"""Expected procs per shot part and per shot."""

import pytest

from app.domain.damage.damage_type import DamageType as D
from app.optimize.fight.timeline.procs import Procs, Seeded, per_shot


def test_total_adds_normal_and_crit_only_procs_per_type() -> None:
    own = Procs({D.SLASH: 0.5, D.HEAT: 0.2}, {D.SLASH: 0.1}, crit_ratio=2.0)
    assert own.total == {D.HEAT: 0.2, D.SLASH: pytest.approx(0.6)}


def test_seeded_keeps_types_with_procs_and_their_seed_ratio() -> None:
    """Crit-only procs (Hunter Munitions) are seeded by the average crit, the rest by the
    average hit."""
    own = Procs({D.SLASH: 0.5, D.HEAT: 0.0}, {D.SLASH: 0.1, D.TOXIN: 0.0}, crit_ratio=2.0)
    assert own.seeded() == [Seeded(D.SLASH, 0.5, 1.0), Seeded(D.SLASH, 0.1, 2.0)]


def test_per_shot_sums_every_part() -> None:
    parts = [Procs({D.HEAT: 0.2}, {}, 1.0), Procs({D.HEAT: 0.3, D.BLAST: 1.0}, {}, 1.0)]
    assert per_shot(parts) == {D.HEAT: pytest.approx(0.5), D.BLAST: 1.0}

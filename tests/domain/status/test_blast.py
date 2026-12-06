import pytest

from app.domain.status.blast import (
    BlastStack,
    blast_bursts,
    blast_detonation,
    blast_detonations,
    blast_hits,
    blast_live,
    blast_proc,
)
from app.domain.status.rules import StatusRules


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
    hits = blast_hits([BlastStack(0.0, 1.0, 30.0), BlastStack(1.0, 1.0, 30.0)], fuse=1.5, cap=10)
    assert hits == [(1.5, 30.0), (2.5, 30.0)]
    longer = blast_hits([BlastStack(0.0, 1.0, 30.0)], fuse=1.5 * 2, cap=10)  # +100% status duration
    assert longer == [(3.0, 30.0)]


def test_ten_blast_stacks_hit_the_target_at_once_for_their_own_damage() -> None:
    """Blast_Damage:21, :23, :59: 10 hits of 30% at once; the 3x burst is not on the target."""
    stacks = [BlastStack(0.1 * i, 1.0, 30.0) for i in range(10)]
    [(at, damage)] = blast_hits(stacks, fuse=1.5, cap=10)
    assert at == pytest.approx(0.9) and damage == pytest.approx(300.0)  # not 3 x 300
    [(at, damage)] = blast_hits([BlastStack(0.0, 0.6, 30.0)], fuse=1.5, cap=10)
    assert at == 1.5 and damage == pytest.approx(18.0)  # expected stacks below one


def test_blast_bursts_only_at_the_cap() -> None:
    """Stacks that run out their fuse deal no radial damage; at the cap all detonate together
    (Blast_Damage:23, :46)."""
    stacks = [
        BlastStack(0.0, 4.0, 10.0),
        BlastStack(1.0, 4.0, 10.0),
        BlastStack(2.0, 4.0, 10.0),
        BlastStack(5.0, 1.0, 10.0),
    ]
    assert blast_bursts(stacks, 1.5, 10) == []  # the first runs out before the third lands
    assert blast_bursts(stacks, 3.0, 10) == [(2.0, 120.0)]


def test_blast_live_counts_the_killing_hit() -> None:
    """Stacks live at the kill detonate, the killing hit's own included (Blast_Damage:65)."""
    stacks = [BlastStack(0.0, 1.0, 10.0), BlastStack(1.0, 1.0, 20.0), BlastStack(2.0, 1.0, 30.0)]
    assert blast_live(stacks, 1.5, 10, 2.0) == pytest.approx(50.0)
    assert blast_live(stacks, 1.5, 10, 1.9) == pytest.approx(20.0)
    assert blast_live(stacks, 1.5, 2, 1.0) == 0.0  # detonated at the cap


def test_blast_stacks_of_two_forms_count_together_each_with_its_fuse() -> None:
    """An Incarnon Form's live stacks join the normal form's toward the cap (Blast_Damage:23);
    each stack runs out on its own fuse."""
    form = [BlastStack(0.1 * i, 1.0, 10.0) for i in range(6)]
    normal = [BlastStack(0.6 + 0.1 * i, 1.0, 20.0) for i in range(4)]
    [(at, damage)] = blast_hits(form + normal, [3.0] * 6 + [1.5] * 4, cap=10)
    assert at == pytest.approx(0.9) and damage == pytest.approx(6 * 10 + 4 * 20)
    short = blast_hits([BlastStack(0.0, 1.0, 10.0), BlastStack(0.5, 1.0, 20.0)], [3.0, 1.0], cap=10)
    assert sorted(short) == [(1.5, 20.0), (3.0, 10.0)]  # the later stack ends first
    assert (
        blast_live([BlastStack(0.0, 1.0, 10.0), BlastStack(0.5, 1.0, 20.0)], [3.0, 1.0], 10, 2.0)
        == 10.0
    )


def test_an_enemy_detonates_at_the_cap_while_alive_and_on_death() -> None:
    """Blast_Damage:23, :46, :65: radially at 10 stacks, and with the stacks live when it
    dies; none after its death."""
    stacks = [BlastStack(0.5 * i, 5.0, 10.0) for i in range(5)]  # 10 stacks at 0.5 s and 1.5 s
    assert blast_detonations(stacks, 1.5, 10, None) == [(0.5, 100.0), (1.5, 100.0)]
    assert blast_detonations(stacks, 1.5, 10, 1.0) == [(0.5, 100.0), (1.0, 50.0)]
    assert blast_detonations(stacks, 1.5, 10, 0.5) == [(0.5, 100.0)]  # none left at the kill

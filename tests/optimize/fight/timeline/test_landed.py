import pytest

from app.domain.damage.damage_type import DamageType as D
from app.domain.status.debuffs import Stacking
from app.gamedata.store import GameData
from app.optimize.fight.conditions import resolve
from app.optimize.fight.loadout import loadout
from app.optimize.fight.timeline import Timeline
from app.optimize.fight.timeline.landed import landed
from app.optimize.fight.timeline.procs import Procs

TAU = Stacking(first=0.1, step=0.1, cap=10)  # Tau_Damage:13


def _procs(normal: dict[D, float]) -> Procs:
    return Procs(normal, {}, 1.0)


def test_tau_stacks_raise_the_status_procs_of_later_shots() -> None:
    """Each live Tau stack: +10% status chance on later hits, up to +100% (Tau_Damage:13);
    a shot's own procs count from the next shot: 4 Tau procs, then 4 + 4 x 0.4."""
    times = [float(i) for i in range(6)]
    base, top = _procs({D.TAU: 4.0, D.SLASH: 1.0}), _procs({D.TAU: 8.0, D.SLASH: 2.0})
    out = landed(times, [base], [top], ({D.TAU: 0.0}, {D.TAU: 0.0}), (TAU, 8.0), None)
    assert out.bonus[:4] == pytest.approx([0.0, 0.4, 0.96, 1.0])
    assert out.live(D.SLASH, 2.5, 8.0) == pytest.approx(3 * 1.0 + (0.0 + 0.4 + 0.96))


def test_forced_procs_gain_nothing_from_tau() -> None:
    """Tau_Damage:17: forced procs make no extra procs; at +100% only the chance part grows."""
    times = [0.0, 1.0, 2.0]
    base, top = _procs({D.TAU: 10.0, D.IMPACT: 1.0}), _procs({D.TAU: 20.0, D.IMPACT: 1.0})
    out = landed(times, [base], [top], ({}, {}), (TAU, 8.0), None)
    assert out.live(D.IMPACT, 2.5, 8.0) == pytest.approx(3.0)


def test_a_tau_gun_gains_status_procs_over_the_fight(gamedata: GameData) -> None:
    """Haalvu deals only Tau: its later shots land more procs than the first."""
    gun = next(w for w in gamedata.weapons if w.name == "Haalvu")
    lo = loadout(gun, [])
    tl = Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules)
    assert tl.landed.bonus[0] == 0.0
    assert tl.landed.bonus[-1] == pytest.approx(1.0)
    first = tl.landed.live(D.TAU, tl.times[1], 8.0)
    assert tl.landed.live(D.TAU, tl.times[40], 0.5) > first


def test_no_tau_leaves_procs_unboosted(gamedata: GameData) -> None:
    gun = next(w for w in gamedata.weapons if w.name == "Soma Prime")
    lo = loadout(gun, [])
    tl = Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules)
    assert tl.landed.bonus == []

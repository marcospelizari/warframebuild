from dataclasses import replace

import pytest

from app.domain.mods.conditions import NO_KILLS
from app.gamedata.enemies import Enemy
from app.gamedata.store import GameData
from app.optimize.fight.combat import Combat
from app.optimize.fight.crowd import crowd_combat
from app.optimize.fight.kill_stacks import CLUMP, Fight, clumped, kill_stacked, off_clock
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.fight.timeline.cycle import form_share


def _strun(data: GameData, arcane: str | None, extra: tuple[str, ...] = ()) -> Loadout:
    w = data.weapon_by_slug["strun-prime"]
    by_name = {m.name: m for m in data.mods.mods}
    arcanes = {a.name: a for a in data.arcanes}
    mods = [by_name[n] for n in ("Point Blank", "Blaze", "Shotgun Barrage", *extra)]
    return loadout(w, mods, arcane=arcanes[arcane] if arcane else None)


def _gunners(data: GameData) -> list[Enemy]:
    return [e for e in data.enemies if e.name == "Heavy Gunner"]


def _fight(data: GameData) -> Fight:
    def fight(lo: Loadout, enemies: list[Enemy]) -> Combat:
        return crowd_combat(lo, enemies, data.factions, data.status_rules)

    return fight


def test_kill_stacks_start_at_zero_and_ramp(gamedata: GameData) -> None:
    """Primary Merciless from 0 stacks (G155): the first fight has none, so it lasts the
    fight at no kills; the clump costs more than at max stacks, less than at none."""
    lo, gunners, fight = _strun(gamedata, "Primary Merciless"), _gunners(gamedata), _fight(gamedata)
    assert kill_stacked(lo)
    c = clumped(lo, gunners, fight)
    cold = fight(replace(lo, kill_times=NO_KILLS), gunners).enemies[0].outcome.cost
    assert c.kill_times is not None
    assert c.kill_times.kills[0][0] == pytest.approx(cold)
    assert sum(n for _, n in c.kill_times.kills) == pytest.approx(CLUMP)
    at_max = fight(lo, gunners).score
    assert at_max < c.score <= fight(replace(lo, kill_times=NO_KILLS), gunners).score


def test_no_kill_stacks_fight_once(gamedata: GameData) -> None:
    """Without a kill-stack effect stacks change no fight: the plain score, with the clump's
    kill times."""
    lo, gunners, fight = _strun(gamedata, None), _gunners(gamedata), _fight(gamedata)
    assert not kill_stacked(lo)
    c = clumped(lo, gunners, fight)
    assert c.score == fight(lo, gunners).score
    assert c.kill_times is not None and c.kill_times.window_s > 0


def test_head_kill_effects_need_a_form_aimed_at_heads(gamedata: GameData) -> None:
    arcane = next(a for a in gamedata.arcanes if a.name == "Primary Deadhead")
    body = loadout(gamedata.weapon_by_slug["braton-prime"], [], arcane=arcane, form="normal")
    assert not kill_stacked(body)
    aimed = loadout(gamedata.weapon_by_slug["rubico-prime"], [], arcane=arcane)
    assert kill_stacked(aimed)


def test_head_kills_are_one_per_target_fight(gamedata: GameData) -> None:
    lo, gunners, fight = _strun(gamedata, "Primary Merciless"), _gunners(gamedata), _fight(gamedata)
    times = clumped(lo, gunners, fight).kill_times
    assert times is not None and len(times.head) == len(times.kills)
    assert all(h <= k for (_, h), (_, k) in zip(times.head, times.kills, strict=True))


@pytest.mark.parametrize(
    ("extra", "arcane"),
    [
        ((), "Primary Merciless"),
        (("Galvanized Hell",), None),
        (("Galvanized Hell",), "Primary Merciless"),
    ],
)
def test_repeated_fights_counted_without_fighting(
    gamedata: GameData,
    monkeypatch: pytest.MonkeyPatch,
    extra: tuple[str, ...],
    arcane: str | None,
) -> None:
    """A target fight that starts as the one before repeats it: counting the rest of the
    clump without fighting gives the same score and kill times as fighting each one."""
    lo, gunners, fight = _strun(gamedata, arcane, extra), _gunners(gamedata), _fight(gamedata)
    assert kill_stacked(lo)
    calls = 0

    def counted(lo: Loadout, enemies: list[Enemy]) -> Combat:
        nonlocal calls
        calls += 1
        return fight(lo, enemies)

    fast = clumped(lo, gunners, counted)
    fast_calls, calls = calls, 0
    monkeypatch.setattr("app.optimize.fight.kill_stacks._repeats", lambda lo: False)
    slow = clumped(lo, gunners, counted)
    assert fast.score == pytest.approx(slow.score, rel=1e-12)
    assert fast.kill_times is not None and slow.kill_times is not None
    assert [k for _, k in fast.kill_times.kills] == pytest.approx(
        [k for _, k in slow.kill_times.kills], rel=1e-12
    )
    assert fast.kill_times.window_s == pytest.approx(slow.kill_times.window_s, rel=1e-12)
    assert fast_calls < calls  # the repeats were skipped


def test_a_fight_off_the_clock_is_the_incarnon_cycle_average(gamedata: GameData) -> None:
    """Strun Prime in Incarnon Form, no kill stacks (G165): each enemy's cost is the lead-in
    fight's and the form-start fight's, weighted by the form's share of its cycle; a gun
    without a gauge cycle fights once."""
    w = gamedata.weapon_by_slug["strun-prime"]
    lo = loadout(w, [], incarnon=gamedata.incarnon_by_id[w.unique_name])
    gunners, fight = _gunners(gamedata), _fight(gamedata)
    share = form_share(lo)
    assert share is not None and 0 < share < 1 and not kill_stacked(lo)
    lead = fight(lo, gunners).enemies[0].cost
    form = fight(replace(lo, form_start=True), gunners).enemies[0].cost
    assert lead != pytest.approx(form)
    mixed = off_clock(lo, gunners, fight)
    assert mixed.enemies[0].cost == pytest.approx((1 - share) * lead + share * form)
    assert clumped(lo, gunners, fight).score == pytest.approx(mixed.score)
    plain = _strun(gamedata, None)
    assert form_share(plain) is None
    assert off_clock(plain, gunners, fight).score == fight(plain, gunners).score

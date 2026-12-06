"""Split procs (Primary Debilitate, saved Primary_Debilitate:2, :10-20)."""

import pytest
from pydantic import ValidationError

from app.domain.damage.damage_type import DamageType as D
from app.domain.mods.effects import Effect, Stat, Support, Trigger, When
from app.domain.status.procs import chance_of_at_least_one, proc_shares
from app.domain.status.split import SPLIT_AT, split_chances
from app.gamedata.store import GameData
from app.optimize.fight.conditions import resolve
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.fight.timeline import Timeline
from app.optimize.fight.timeline.procs import part_procs, split_procs

DEBILITATE = "Primary Debilitate"


def _gas(data: GameData, arcane: str | None) -> Loadout:
    """Braton Prime with Gas (Heat + Toxin) and no Heat or Toxin of its own."""
    weapon = next(w for w in data.weapons if w.name == "Braton Prime")
    by_name = {m.name: m for m in data.mods.mods}
    arcanes = {a.name: a for a in data.arcane_by_id.values()}
    mods = [by_name[n] for n in ("Serration", "Thermite Rounds", "Malignant Force")]
    return loadout(
        weapon,
        mods,
        form="normal",
        sets=data.set_by_id,
        arcane=arcanes[arcane] if arcane else None,
    )


def test_debilitate_is_modelled(gamedata: GameData) -> None:
    arcane = next(a for a in gamedata.arcane_by_id.values() if a.name == DEBILITATE)
    assert arcane.effects.support == Support.PARTIAL
    assert [e.stat for e in arcane.effects.effects] == [Stat.SPLIT_PROC]


def test_split_proc_needs_an_any_type_status_trigger() -> None:
    with pytest.raises(ValidationError):
        Effect(stat=Stat.SPLIT_PROC, value=1.0)
    with pytest.raises(ValidationError):
        Effect(
            stat=Stat.SPLIT_PROC,
            value=1.0,
            when=When(trigger=Trigger.ON_STATUS, trigger_damage_type=D.GAS),
        )


def test_each_part_gets_half_the_chance() -> None:
    assert split_chances(0.7, D.GAS) == {D.HEAT: 0.35, D.TOXIN: 0.35}
    assert split_chances(1.0, D.BLAST) == {D.HEAT: 0.5, D.COLD: 0.5}


def test_split_procs_per_projectile_that_procs_the_element(gamedata: GameData) -> None:
    lo = _gas(gamedata, DEBILITATE)
    res = resolve(lo, on_head=False)
    hit, attack = res.shot.hits[0], lo.parts[0][1]
    split = split_procs(hit, attack, res.forced)
    assert set(split) == {D.GAS}
    met = chance_of_at_least_one(hit.status_chance, proc_shares(hit.damage)[D.GAS])
    each = 0.5 * met * hit.multishot
    assert split[D.GAS].normal == {D.HEAT: pytest.approx(each), D.TOXIN: pytest.approx(each)}


def test_no_split_procs_below_ten_stacks_then_on(gamedata: GameData) -> None:
    rules = gamedata.status_rules
    lo = _gas(gamedata, DEBILITATE)
    tl = Timeline(lo, resolve(lo, on_head=False), None, None, rules)
    plain_lo = _gas(gamedata, None)
    plain = Timeline(plain_lo, resolve(plain_lo, on_head=False), None, None, rules)
    assert tl.split is not None
    on = [i for i, s in enumerate(tl.split.on) if s]
    assert on and on[0] > 0
    first = on[0]
    assert tl.stacks(D.GAS, tl.times[first - 1]) < SPLIT_AT <= tl.stacks(D.GAS, tl.times[first])
    assert all(tl.split.on[i] == {D.GAS} for i in on)
    window = tl.window[D.HEAT] * tl.duration
    before, after = tl.times[first], tl.times[first + 1]
    # Nothing of Heat or Toxin before; the shots from `first` on add them.
    for dt in (D.HEAT, D.TOXIN):
        assert plain.landed.live(dt, before, window) == 0.0
        assert tl.landed.live(dt, before, window) == 0.0
        assert tl.landed.live(dt, after, window) > 0.0
    assert tl.landed.live(D.HEAT, after, window) == pytest.approx(
        tl.landed.live(D.TOXIN, after, window)
    )
    assert tl.status_types_at(after) > tl.status_types_at(before)


def test_without_split_procs_nothing_changes(gamedata: GameData) -> None:
    lo = _gas(gamedata, None)
    tl = Timeline(lo, resolve(lo, on_head=False), None, None, gamedata.status_rules)
    assert tl.split is None and tl.landed.split is None


def test_a_split_proc_with_a_damage_type_counts_once(gamedata: GameData) -> None:
    """Only `split_procs` counts it: a damage type on it adds no forced proc."""
    lo = _gas(gamedata, DEBILITATE)
    res = resolve(lo, on_head=False)
    hit, attack = res.shot.hits[0], lo.parts[0][1]
    typed = tuple(e.model_copy(update={"damage_type": D.GAS}) for e in res.forced)
    plain = part_procs(hit, attack, None, None, res.shot, res.forced)
    assert part_procs(hit, attack, None, None, res.shot, typed) == plain

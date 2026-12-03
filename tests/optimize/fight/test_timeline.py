import math
from dataclasses import replace

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.damage.direct_bonus import DirectBonus, with_direct_bonus
from app.domain.enemies.combat import INDEX
from app.domain.mods.effects import Support
from app.domain.status.dot import dot_seed, dot_tick
from app.gamedata.models import Effects, Mod, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.conditions import resolve
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.fight.shot import own_procs
from app.optimize.fight.timeline import Timeline
from app.parse.effects import parse

SLASH = DamageType.SLASH
PUNCTURE = DamageType.PUNCTURE
ELECTRICITY = DamageType.ELECTRICITY


def _lo(data: GameData, gun: str, *mods: str) -> Loadout:
    weapon: Weapon = next(w for w in data.weapons if w.name == gun)
    by_name: dict[str, Mod] = {m.name: m for m in data.mods.mods}
    return loadout(weapon, [by_name[n] for n in mods], form="normal", sets=data.set_by_id)


def test_galvanized_bonus_follows_the_status_types_on_the_target(gamedata: GameData) -> None:
    """Galvanized_Aptitude:42: no bonus on the hit that procs, +40% x 2 stacks per status
    type on the following hits, added to the damage bonuses (Braton Prime: adding)."""
    lo = _lo(gamedata, "Braton Prime", "Serration", "Galvanized Aptitude")
    res = resolve(lo, on_head=False)
    events = Timeline(lo, res, None, None, gamedata.status_rules).events()
    hit, attack = res.shot.hits[0], lo.parts[0][1]
    assert math.fsum(events[0].armored) == pytest.approx(hit.average_shot())
    procs = own_procs(hit, attack)
    # one projectile: a type is live after shot 1 with the chance that shot procced it
    types = math.fsum(min(1.0, p) for p in procs.values())
    assert hit.multishot == 1
    second = with_direct_bonus(hit, DirectBonus.ADDING, 0.8 * types)
    assert second.damage_multiplier == pytest.approx(2.65 + 0.8 * types)
    puncture = gamedata.status_rules.stacking(DamageType.PUNCTURE).value(
        procs.get(DamageType.PUNCTURE, 0.0)
    )
    shot_2 = next(e for e in events if e.time > events[0].time and math.fsum(e.armored) > 0)
    assert math.fsum(shot_2.armored) == pytest.approx(second.average_shot(chance_add=puncture))
    third = Timeline(lo, res, None, None, gamedata.status_rules)
    t3 = third.times[2]  # two shots live: chance of at least one proc, not min(1, 2p)
    live = math.fsum(1 - (1 - p) ** 2 for p in procs.values())
    assert third.status_types_at(t3) == pytest.approx(live)


def test_hunter_munitions_bleeds_carry_the_crit(gamedata: GameData) -> None:
    """Hunter_Munitions: 30% forced Slash per crit; its bleed is seeded by the crit, not by
    the average hit."""
    lo = _lo(gamedata, "Braton Prime", "Hunter Munitions")
    res = resolve(lo, on_head=False)
    hit, attack = res.shot.hits[0], lo.parts[0][1]
    events = Timeline(lo, res, None, None, gamedata.status_rules).events()
    first = events[0].time
    tick = next(e for e in events if e.time == pytest.approx(first + 1.0))
    seed = dot_seed(hit.modded_base, hit.hit_factor())
    own = own_procs(hit, attack).get(SLASH, 0.0)
    forced = 0.3 * min(1.0, hit.critical_chance) * hit.multishot
    dot = gamedata.status_rules.dot(SLASH)
    assert dot is not None
    crit_seed = seed * hit.crit_only_ratio()
    expected = own * dot_tick(dot, seed, SLASH) + forced * dot_tick(dot, crit_seed, SLASH)
    assert forced > 0
    assert tick.unarmored[INDEX[SLASH]] == pytest.approx(expected)


def test_no_direct_bonus_without_kill_stack_mods(gamedata: GameData) -> None:
    lo = _lo(gamedata, "Braton Prime", "Serration")
    res = resolve(lo, on_head=False)
    assert res.direct == 0
    with_bonus = Timeline(lo, replace(res, direct=0.8), None, None, gamedata.status_rules).events()
    plain = Timeline(lo, res, None, None, gamedata.status_rules).events()
    assert math.fsum(with_bonus[0].armored) == pytest.approx(math.fsum(plain[0].armored))
    total = [math.fsum(math.fsum(e.armored) for e in events) for events in (with_bonus, plain)]
    assert total[0] > total[1]


def test_max_puncture_stacks_line_raises_the_cap_to_six(gamedata: GameData) -> None:
    """U13: "+1 max Puncture stacks" (Bore preview) counts a 6th Weakened stack, +5% crit
    chance more (Puncture_Damage:18-20); the shared rules keep 5."""
    parsed = parse(["+1 max Puncture stacks"])
    assert parsed.support == Support.FULL
    lo = _lo(gamedata, "Braton Prime", "Serration")
    bonus = Effects(support=parsed.support, effects=parsed.effects, unparsed=[])
    capped = replace(lo, named=[*lo.named, ("Bore preview", bonus)])
    rules = gamedata.status_rules
    plain = Timeline(lo, resolve(lo, on_head=False), None, None, rules)
    more = Timeline(capped, resolve(capped, on_head=False), None, None, rules)
    assert (plain.rules.stacking(PUNCTURE).cap, more.rules.stacking(PUNCTURE).cap) == (5, 6)
    assert rules.stacking(PUNCTURE).cap == 5
    hit = plain.res.shot.hits[0]
    last = plain.times[-1]  # ~8.6 expected stacks on the target by then
    for timeline, chance in ((plain, 0.25), (more, 0.30)):
        shot = next(e for e in timeline.events() if e.time == pytest.approx(last))
        assert math.fsum(shot.armored) == pytest.approx(hit.average_shot(chance_add=chance))


def test_electricity_pellets_of_one_shot_tick_with_one_plus_one(gamedata: GameData) -> None:
    """Calculation:633: same-pulse Electricity contributions are one number, the +1 once.
    Hek's pellets proc at the same moment, so their tick adds the +1 once, not per pellet."""
    lo = _lo(gamedata, "Hek", "Charged Shell", "Shell Shock", "Hell's Chamber")
    res = resolve(lo, on_head=False)
    tl = Timeline(lo, res, None, None, gamedata.status_rules)
    events = tl.events()
    hit, attack = res.shot.hits[0], lo.parts[0][1]
    p = own_procs(hit, attack)[ELECTRICITY]
    dot = gamedata.status_rules.dot(ELECTRICITY)
    assert dot is not None and p > 1
    seed = dot_seed(hit.modded_base, hit.hit_factor())
    factor = dot_tick(dot, seed, ELECTRICITY, hit.element_bonus.get(ELECTRICITY, 0.0)) / (seed + 1)
    tick = next(e for e in events if e.time == pytest.approx(tl.times[0] + 1.0))
    assert tick.armored[INDEX[ELECTRICITY]] == pytest.approx((p * seed + 1) * factor)

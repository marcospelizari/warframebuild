"""One build from loaded data: arsenal stats and hit DPS (no search).

Body DPS is hip-fire with unconditional effects, as the arsenal shows. A form aimed at heads
(reference/headshot.json) also gets head DPS on a given head: aiming, the sniper's highest
zoom bonus, and headshot-triggered effects at 0 and at max stacks (PLAN G70).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from app.domain.damage.damage_type import DamageType
from app.domain.damage.hit import ModdedHit, modded_hit
from app.domain.mods.effects import Support
from app.domain.weapons.fire_rate import Firing, charge_time, shooting_share
from app.domain.weapons.forms import NORMAL, Form
from app.domain.weapons.headshot import Head
from app.domain.weapons.kinds import ShotType
from app.gamedata.incarnon import Gauge, Incarnon
from app.gamedata.models import Effects, Headshot, Mod, Weapon
from app.optimize.fight.head import HEAD_TRIGGERS, head_burst
from app.optimize.fight.loadout import ZOOM, Loadout, loadout
from app.optimize.fight.shot import summary_stats


@dataclass(frozen=True)
class Evaluation:
    hit: ModdedHit  # first part of the shot; DE's summary for a split normal-form shot
    form: Form
    perks: list[str]
    fire_rate: float  # effective, shots/s
    fire_rate_stat: float | None  # modded Fire Rate stat; None = no delay between shots
    firing: Firing  # how the scored form fires (click cap, spool-down)
    charge_time: float | None  # modded, of the whole shot (a volley: all its rockets)
    magazine: float | None
    reload_time: float
    direct_burst_dps: float
    direct_sustained_dps: float | None  # None: one shot costs more ammo than the magazine
    bonus_element: tuple[DamageType, float] | None
    ammo_cost_assumed: bool  # attack lists none -> 1
    not_modelled: list[tuple[str, Effects]]  # entries partly or not modelled (R6, G102)
    sets: list[str]  # mod set bonuses applied (gun pieces only)
    inactive_perks: list[str]  # chosen perks that do nothing in this form
    aoe_parts: bool  # AoE parts counted at full damage on the target
    note: str | None  # main_attack.json limit for this gun
    headshot: Headshot | None  # this form is aimed at heads (R5); None = body
    # Burst DPS on `head` with headshot-triggered effects at 0 and at max stacks.
    head_burst_dps: tuple[float, float] | None = None
    head_triggered: tuple[str, ...] = ()  # entries whose headshot-triggered effects count
    charges: bool = False  # `magazine` is the Incarnon Form's own charges, no reload
    gauge: Gauge | None = None  # the form's fill count: fights start in the normal form


def evaluate(
    weapon: Weapon,
    mods: Sequence[Mod],
    bonus: DamageType | None = None,
    incarnon: Incarnon | None = None,
    perks: Sequence[str] = (),
    form: Form | None = None,
    head: Head | None = None,
) -> Evaluation:
    """`head`: the head a form aimed at heads is scored on (the reference head in /calc)."""
    return evaluate_loadout(loadout(weapon, mods, bonus, incarnon, perks, form), head)


def evaluate_loadout(lo: Loadout, head: Head | None = None) -> Evaluation:
    weapon = lo.weapon
    body = lo.shot(lo.body_bonuses())
    burst = math.fsum(h.average_shot() for h in body.hits) * body.rate
    head_dps: tuple[float, float] | None = None
    triggered: tuple[str, ...] = ()
    named = list(lo.named)
    if lo.mark and head:
        head_dps = (
            head_burst(lo.shot(lo.head_bonuses(False)), lo.parts, head, lo.mark),
            head_burst(lo.shot(lo.head_bonuses(True)), lo.parts, head, lo.mark),
        )
        triggered = tuple(
            n for n, e in lo.aimed() if any(x.when.trigger in HEAD_TRIGGERS for x in e.effects)
        )
    if lo.mark and weapon.zoom and weapon.zoom.support != Support.FULL:
        named.append((ZOOM, weapon.zoom))  # the zoom belongs to every form aimed at heads
    parts, mark, picked = lo.parts, lo.mark, lo.picked
    hit = body.hits[0]
    if lo.form == NORMAL and weapon.shot_parts:  # the arsenal shows DE's summary
        hit = modded_hit(summary_stats(weapon), lo.body_bonuses(), lo.bonus_element)
        hit = replace(hit, multishot=hit.multishot * body.rockets)  # the volley's rockets
    return Evaluation(
        hit=hit,
        form=lo.form,
        perks=[p.name for p in picked],
        fire_rate=body.rate,
        fire_rate_stat=None
        if body.firing.fire_rate is None
        else body.firing.fire_rate * body.rate_factor,
        firing=body.firing,
        charge_time=charge_time(body.firing, body.rate_factor),
        magazine=body.magazine,
        reload_time=body.firing.reload_time,
        direct_burst_dps=burst,
        direct_sustained_dps=None
        if body.magazine is not None and body.firing.ammo_cost > body.magazine
        else burst * shooting_share(body.firing, body.rate),
        bonus_element=lo.bonus_element,
        ammo_cost_assumed=body.ammo_cost_assumed,
        not_modelled=[(n, e) for n, e in named if e.support != Support.FULL],
        sets=lo.sets,
        inactive_perks=[p.name for p in picked if p not in lo.active],
        aoe_parts=any(a is not None and a.shot_type == ShotType.AOE for _, a in parts[1:]),
        note=lo.fired.note,
        headshot=mark,
        head_burst_dps=head_dps,
        head_triggered=triggered,
        charges=body.charges,
        gauge=lo.fired.gauge,
    )

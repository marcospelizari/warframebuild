"""An Incarnon gun's fight, form by form (the one owner of when it switches).

With a gauge fill count the fight starts in the normal form: its first shots fill the gauge
(every pellet a weakpoint or direct hit, `Gauge.shots`), then it transmutes, an animation of
the normal form's reload ("Mode switching ... has an animation equal to the weapon's reload
speed", saved Strun_Incarnon_Genesis:19; "Entering Incarnon Form counts as reloading but
exiting does not", :75). The form fires its charges, then reverts at once with a full
magazine ("Once all ammunition is expended, the Laetum reverts to its normal form", saved
Laetum:42; Incarnon:184; Strun_Incarnon_Genesis:20), and the gauge fills again.

The cycle is one clock over a mission: "Charges and Incarnon Form persist through all
activities" (Strun_Incarnon_Genesis:24). A clumped target fight joins it at its run start
(`KillTimes.phase`), from that fight's own rates; every other fight at
the lead-in, so no fight starts with charges it did not fill; a fight off that clock is
scored at the lead-in and at the form's start (`form_share`, `kill_stacks.off_clock`,
G165). Without a fill count the fight starts in the form with full charges and stays in
the normal form after the revert.
"""

from dataclasses import dataclass, replace

from app.domain.weapons.fire_rate import charge_shots, shot_times
from app.domain.weapons.forms import BOTH, NORMAL
from app.domain.weapons.headshot import Head
from app.gamedata.models import Effects, Headshot
from app.optimize.fight.conditions import Resolved, resolve
from app.optimize.fight.loadout import Loadout, fired_form, perk_effects
from app.optimize.fight.shooter import Shooter
from app.optimize.fight.shot import Shot
from app.optimize.fight.timeline.landed import TIME_EPS

Shots = tuple[float, ...]


@dataclass(frozen=True)
class Stretch:
    """Shots in one form: the normal form aims at heads only when it is aimed (else body)."""

    lo: Shooter
    res: Resolved
    head: Head | None
    times: Shots


@dataclass(frozen=True)
class Cycle:
    lead_in: Stretch | None  # normal-form shots before the first form stretch
    form: Shots  # the first Incarnon Form stretch's shots
    after: tuple[Stretch, ...]  # then the normal form and the form in turn
    fill: int | None = None  # normal-form shots that fill the gauge
    period: float | None = None  # s: lead-in, transmute and the form's charges


def normal_form(lo: Loadout) -> Loadout:
    """The same build in its normal form: perks for both forms or the normal one only, with
    their normal-form lines (form-only lines stop), normal shot parts and aim; every other
    entry kept."""
    weapon = lo.weapon
    active = [p for p in lo.picked if p.form in (BOTH, NORMAL)]
    normal = {p.name: (p.name, perk_effects(p, NORMAL)) for p in active}
    in_form = [(p.name, perk_effects(p, lo.form)) for p in lo.active]
    named: list[tuple[str, Effects]] = []
    for x in lo.named:  # each perk entry swapped in its slot: elements combine in order
        if x not in in_form:
            named.append(x)
        elif x[0] in normal:
            named.append(normal.pop(x[0]))
    return replace(
        lo,
        fired=fired_form(weapon, None, NORMAL),
        active=active,
        named=named + list(normal.values()),
    )


@dataclass(frozen=True)
class _Plan:
    """An Incarnon form's cycle parts: the normal form that fills its gauge and the times."""

    normal: Loadout
    n: Resolved  # the normal form, resolved
    aimed: Head | None  # the normal form's aim
    charges: int
    fill: int | None  # normal-form shots that fill the gauge; None: no gauge cycle
    switch: float  # s: the transmute
    period: float | None  # s: lead-in, transmute and the form's charges
    form_s: float | None  # s: the form's charges from its start


@dataclass(frozen=True)
class _Normal:
    """The normal form that fills a build's gauge: from the build and whether it aims."""

    normal: Loadout
    n: Resolved  # the normal form, resolved
    fill: int | None  # normal-form shots that fill the gauge
    switch: float  # s: the transmute
    lead: float | None  # s: the fill's last shot


# Each build's `_Normal` by identity (a Loadout holds lists) and aim: one evaluation builds
# a timeline per head group, fight start and horizon, all with the same build (G168).
_NORMALS: dict[tuple[int, bool], tuple[Loadout, _Normal]] = {}
_KEPT = 64


def _normal(lo: Loadout, at_head: bool) -> _Normal:
    hit = _NORMALS.get((id(lo), at_head))
    if hit is not None and hit[0] is lo:
        return hit[1]
    normal = _filling(lo, normal_form(lo))
    n = resolve(normal, at_head and normal.mark is not None)
    gauge = lo.fired.gauge
    fill = gauge.shots(n.shot.hits[0].multishot) if gauge and n.shot.hits else None
    switch = n.shot.firing.reload_time  # entering the form only
    if gauge and gauge.transmute_s is not None:
        switch = gauge.transmute_s  # measured (reference/main_attack.json)
    out = _Normal(normal, n, fill, switch, _nth(n.shot, fill) if fill else None)
    if len(_NORMALS) >= _KEPT:
        _NORMALS.clear()
    _NORMALS[(id(lo), at_head)] = (lo, out)  # `lo` kept: its id is not reused while cached
    return out


def _plan(lo: Shooter, res: Resolved, head: Head | None) -> _Plan | None:
    shot = res.shot
    charges = charge_shots(shot.firing) if shot.firing.ends_when_empty else None
    if charges is None or not isinstance(lo, Loadout):
        return None
    m = _normal(lo, head is not None)
    aimed = head if m.normal.mark is not None else None
    form_s = _nth(shot, charges) if m.fill else None
    if m.lead is None or form_s is None:
        return _Plan(m.normal, m.n, aimed, charges, None, m.switch, None, None)  # never filled
    period = m.lead + m.switch + form_s
    return _Plan(m.normal, m.n, aimed, charges, m.fill, m.switch, period, form_s)


def form_share(lo: Shooter) -> float | None:
    """The share of `lo`'s gauge cycle spent in the form; None: no gauge cycle."""
    p = _plan(lo, resolve(lo, False), None)
    if p is None or p.period is None or p.form_s is None:
        return None
    return p.form_s / p.period


def cycle(lo: Shooter, res: Resolved, until: float, head: Head | None) -> Cycle | None:
    """The form's fight to `until`; None for a form that fires no charges of its own. With
    `Loadout.form_start` it starts at the form's first stretch, charges full (G165)."""
    p = _plan(lo, res, head)
    if p is None:
        return None
    assert isinstance(lo, Loadout)
    shot, normal, n = res.shot, p.normal, p.n
    phase = 0.0
    if p.period is not None and p.form_s is not None:
        if lo.form_start:
            phase = p.period - p.form_s  # the lead-in's last shot and the transmute
        elif lo.kill_times is not None:
            phase = lo.kill_times.phase(p.period)
    kept = [
        (in_form, tuple(t - phase for t in times if t - phase > TIME_EPS))
        for in_form, times in _run(shot, n.shot, p.fill, p.charges, p.switch, phase + until)
    ]
    kept = [(in_form, times) for in_form, times in kept if times]

    def stretch(in_form: bool, times: Shots) -> Stretch:
        return Stretch(lo, res, head, times) if in_form else Stretch(normal, n, p.aimed, times)

    first = 0 if kept and kept[0][0] else 1
    lead_in = stretch(*kept[0]) if first and kept else None
    form = kept[first][1] if first < len(kept) else ()
    after = tuple(stretch(*k) for k in kept[first + 1 :])
    return Cycle(lead_in, form, after, p.fill, p.period)


def _filling(lo: Loadout, normal: Loadout) -> Loadout:
    """The normal form that fills a weak-point gauge aims at heads (`Loadout.head_fill`)."""
    if not lo.head_fill or normal.mark is not None:
        return normal
    mark = Headshot(form=NORMAL, reason="weak-point gauge fill", source=None)
    return replace(normal, fired=replace(normal.fired, mark=mark))


def _run(
    shot: Shot, normal: Shot, fill: int | None, charges: int, switch: float, until: float
) -> list[tuple[bool, Shots]]:
    """(in form, shots) of each stretch from the mission's start to `until`."""
    out: list[tuple[bool, Shots]] = []
    start = 0.0
    if fill:
        lead = _shots(normal, 0.0, until, fill)
        out.append((False, lead))
        if len(lead) < fill:
            return out
        start = lead[-1] + switch
    while True:
        form = _shots(shot, start, until)
        out.append((True, form))
        if len(form) < charges:
            return out
        back = _shots(normal, form[-1], until, fill)
        out.append((False, back))
        if fill is None or len(back) < fill:
            return out
        start = back[-1] + switch


def _nth(shot: Shot, k: int) -> float | None:
    """When `shot`'s `k`-th shot lands from a full magazine; None: it never does."""
    horizon = 16.0
    while horizon < 1e5:
        times = shot_times(shot.firing, shot.rate_factor, horizon)
        if len(times) >= k:
            return times[k - 1]
        if not times:
            return None
        horizon *= 4
    return None


def _shots(shot: Shot, start: float, until: float, most: int | None = None) -> Shots:
    """`shot`'s times from `start` with a full magazine (or charges): at most `most`."""
    if start >= until:
        return ()
    times = shot_times(shot.firing, shot.rate_factor, until - start)
    return tuple(start + t for t in times[:most])

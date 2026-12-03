"""The normal form an Incarnon Form reverts to once its charges are spent: "Once all
ammunition is expended, the Laetum reverts to its normal form" (saved Laetum:42), its
magazine refilled "as if it were reloaded" (Incarnon:184). No page gives a delay: none."""

from dataclasses import dataclass, replace

from app.domain.fire_rate import charge_shots, shot_times
from app.domain.headshot import Head
from app.gamedata.models import Effects
from app.optimize.fight.conditions import Resolved, resolve
from app.optimize.fight.loadout import Loadout, form_parts, perk_effects
from app.optimize.fight.shooter import Shooter
from app.optimize.fight.shot import Shot


@dataclass(frozen=True)
class Reverted:
    lo: Loadout
    res: Resolved
    head: Head | None  # the normal form's aim: body when it is not aimed at heads
    times: tuple[float, ...]  # its shots, from the last charge on


def normal_form(lo: Loadout) -> Loadout:
    """The same build in its normal form: perks for both forms or the normal one only, with
    their normal-form lines (form-only lines stop), normal shot parts and aim; every other
    entry kept."""
    weapon = lo.weapon
    active = [p for p in lo.picked if p.form in ("both", "normal")]
    normal = {p.name: (p.name, perk_effects(p, "normal")) for p in active}
    in_form = [(p.name, perk_effects(p, lo.form)) for p in lo.active]
    named: list[tuple[str, Effects]] = []
    for x in lo.named:  # each perk entry swapped in its slot: elements combine in order
        if x not in in_form:
            named.append(x)
        elif x[0] in normal:
            named.append(normal.pop(x[0]))
    return replace(
        lo,
        form="normal",
        active=active,
        named=named + list(normal.values()),
        parts=form_parts(weapon, None, "normal"),
        no_multishot=set(),
        mark=next((h for h in weapon.headshot if h.form == "normal"), None),
        note=None,
        main=None,
    )


def reverted(
    lo: Shooter, shot: Shot, times: list[float], until: float, head: Head | None
) -> Reverted | None:
    """The normal form's shots after the last charge; None while charges last to `until`."""
    last = charge_shots(shot.firing) if shot.firing.ends_when_empty else None
    if last is None or len(times) != last or not isinstance(lo, Loadout):
        return None
    normal = normal_form(lo)
    aimed = head if normal.mark is not None else None
    res = resolve(normal, aimed is not None)
    start = times[-1]
    after = shot_times(res.shot.firing, res.shot.rate_factor, until - start)
    return Reverted(normal, res, aimed, tuple(start + t for t in after))

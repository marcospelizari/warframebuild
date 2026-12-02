"""One shot of a build: modded hit per shot part and the firing that sets the rate."""

from dataclasses import dataclass, replace
from typing import Literal

from app.domain.effects import DamageType, Operation, Stat
from app.domain.fire_rate import Firing, effective_fire_rate, full_charge_volley
from app.domain.hit import AttackStats, Bonus, ModdedHit, modded_hit
from app.domain.stats import modded, modded_time
from app.domain.status import expected_procs, proc_shares
from app.gamedata.models import BOW, Attack, Weapon

Form = Literal["normal", "incarnon"]


@dataclass(frozen=True)
class Shot:
    hits: list[ModdedHit]  # one per shot part
    rate: float  # effective shots/s
    rate_factor: float  # fire-rate multiplier from mods (charge time divides by it)
    magazine: float | None
    firing: Firing
    ammo_cost_assumed: bool
    rockets: int = 1  # full-charge volley: rockets per shot, each a whole shot of `hits`
    charges: bool = False  # `magazine` is the Incarnon Form's own charges


def shot(
    weapon: Weapon,
    parts: list[tuple[AttackStats, Attack | None]],
    no_multishot: set[str],
    b: list[Bonus],
    bonus_element: tuple[DamageType, float] | None,
    form: Form,
    main: str | None = None,
) -> Shot:
    """`main`: the Incarnon Form part that alone takes the form-only base lines (Strun Prime
    arsenal, AoE part without Brutal Edge's +48% form status: tests/golden/arsenal.json
    `strun-prime-brutal-edge-incarnon-aoe`, read 2026-12-02; no saved wiki line)."""
    others = [x for x in b if x[0].when.form != "incarnon" or x[0].operation != Operation.BASE]
    hits = []
    for stats, a in parts:
        own = b if a is not None and a.name == main else others
        if a and a.name in no_multishot:
            own = [x for x in own if x[0].stat != Stat.MULTISHOT]
        hits.append(modded_hit(stats, own, bonus_element))
    attack = parts[0][1]
    ammo_cost = attack.ammo_cost if attack and attack.ammo_cost is not None else None
    # Incarnon Form fires its own charges, which magazine mods leave alone (saved
    # Incarnon:184, :1113); without a charge count it uses the normal magazine.
    charges = attack.incarnon_charges if form == "incarnon" and attack else None
    magazine: float | None = None
    if charges is not None:
        magazine = float(charges)
    elif weapon.magazine_size is not None:
        magazine = modded(weapon.magazine_size, Stat.MAGAZINE_CAPACITY, b)
    reload = modded_time(weapon.reload_time, modded(1.0, Stat.RELOAD_SPEED, b) - 1)
    base_rate = attack.fire_rate if form == "incarnon" and attack else None
    charge = attack.charge_time if attack else None
    rockets = 1
    if weapon.full_charge_volley and charge and magazine is not None and charges is None:
        rockets, charge = full_charge_volley(charge, magazine)
        hits = [replace(h, multishot=h.multishot * rockets) for h in hits]
        ammo_cost = magazine  # the volley empties the magazine
    firing = Firing(
        fire_rate=base_rate or weapon.fire_rate,
        charge_time=charge,
        burst_count=attack.burst_count if attack else None,
        burst_delay=attack.burst_delay if attack else None,
        bow=weapon.weapon_type == BOW,
        magazine=magazine,
        ammo_cost=1.0 if ammo_cost is None else ammo_cost,
        reload_time=reload,  # battery guns: recharge = reload (G59)
        no_reload=weapon.no_reload,
        reload_replaces_shot=weapon.reload_replaces_shot,
        ends_when_empty=charges is not None,
    )
    factor = modded(1.0, Stat.FIRE_RATE, b)
    rate = effective_fire_rate(firing, factor)
    return Shot(
        hits, rate, factor, magazine, firing, ammo_cost is None, rockets, charges is not None
    )


def own_procs(hit: ModdedHit, attack: Attack | None) -> dict[DamageType, float]:
    """Expected damage-type procs of one shot part per shot: status chance by damage share
    plus the attack's forced procs, x multishot."""
    forced = (attack.forced_procs or []) if attack is not None else []
    each = expected_procs(hit.status_chance, proc_shares(hit.damage), forced)
    return {t: p * hit.multishot for t, p in each.items() if isinstance(t, DamageType)}

"""One shot of a build: modded hit per shot part and the firing that sets the rate."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import NamedTuple, Protocol

from app.domain.damage.damage_type import DamageType
from app.domain.damage.hit import AttackStats, Bonus, ModdedHit, modded_hit
from app.domain.mods.effects import Operation, Stat
from app.domain.mods.stats import modded, modded_time
from app.domain.status.procs import expected_procs, proc_shares
from app.domain.weapons.fire_rate import Firing, effective_fire_rate, full_charge_volley
from app.domain.weapons.forms import INCARNON, Form
from app.domain.weapons.kinds import FireTrigger, WeaponType
from app.gamedata.incarnon import Gauge
from app.gamedata.models import Attack, Headshot, Weapon


class Rolled(Protocol):
    """Crit and status stats of a weapon or one of its attacks."""

    @property
    def critical_chance(self) -> float: ...

    @property
    def critical_multiplier(self) -> float: ...

    @property
    def status_chance(self) -> float: ...


class Part(NamedTuple):
    """One part of a shot: its own stats and its WFCD attack (None: the summary stats)."""

    stats: AttackStats
    attack: Attack | None


@dataclass(frozen=True)
class FiredForm:
    """The form a gun fires (G151: one owner): its shot parts, the parts multishot skips, the
    part that takes the form-only base lines, its aim and its main_attack.json note. The
    Incarnon Form fires its first part's own charges at that attack's rate."""

    name: Form
    parts: list[Part]
    no_multishot: frozenset[str] = frozenset()
    main: str | None = None
    mark: Headshot | None = None  # this form is aimed at heads
    note: str | None = None
    # The Incarnon Form's own charges, magazine mods leave them alone (saved Incarnon:184,
    # :1113); None: the normal magazine.
    charges: int | None = None
    gauge: Gauge | None = None  # the Incarnon Form's fill count; None: the fight starts in it

    @property
    def fire_rate(self) -> float | None:
        attack = self.parts[0].attack
        return attack.fire_rate if self.name == INCARNON and attack else None


def stats_of(
    source: Rolled, damage: Mapping[DamageType, float], multishot: float = 1.0
) -> AttackStats:
    """`source`'s crit and status stats with `damage` (gun or melee)."""
    return AttackStats(
        damage=damage,
        critical_chance=source.critical_chance,
        critical_multiplier=source.critical_multiplier,
        status_chance=source.status_chance,
        multishot=multishot,
    )


def summary_stats(weapon: Weapon) -> AttackStats:
    """DE's summary stats: the whole normal-form shot, as the arsenal shows it."""
    return stats_of(weapon, weapon.damage, weapon.multishot)


def attack_stats(weapon: Weapon, a: Attack) -> AttackStats:
    """One WFCD attack's own stats (Incarnon Form parts, the primer's blast); a lingering
    cloud's ticks count as hits of the shot."""
    return stats_of(a, a.damage, (a.multishot or weapon.multishot) * a.ticks)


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
    form: FiredForm,
    b: list[Bonus],
    bonus_element: tuple[DamageType, float] | None,
) -> Shot:
    """`form.main`: the Incarnon Form part that alone takes the form-only base lines (Strun
    arsenal, AoE part without Brutal Edge's +48% form status: tests/golden/arsenal.json
    `strun-prime-brutal-edge-incarnon-aoe`, read 2026-12-02; no saved wiki line)."""
    others = [x for x in b if x[0].when.form != INCARNON or x[0].operation != Operation.BASE]
    hits = []
    for stats, a in form.parts:
        own = b if a is not None and a.name == form.main else others
        if a and a.name in form.no_multishot:
            own = [x for x in own if x[0].stat != Stat.MULTISHOT]
        hits.append(modded_hit(stats, own, bonus_element))
    attack = form.parts[0].attack
    ammo_cost = attack.ammo_cost if attack and attack.ammo_cost is not None else None
    charges = form.charges
    magazine: float | None = None
    if charges is not None:
        magazine = float(charges)
    elif weapon.magazine_size is not None:
        magazine = modded(weapon.magazine_size, Stat.MAGAZINE_CAPACITY, b)
    reload = modded_time(weapon.reload_time, modded(1.0, Stat.RELOAD_SPEED, b) - 1)
    base_rate = form.fire_rate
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
        bow=weapon.weapon_type == WeaponType.BOW,
        magazine=magazine,
        ammo_cost=1.0 if ammo_cost is None else ammo_cost,
        reload_time=reload,  # battery guns: recharge = reload (G59)
        no_reload=weapon.no_reload,
        reload_replaces_shot=weapon.reload_replaces_shot,
        ends_when_empty=charges is not None,
        clicked=_clicked(weapon, attack),
        spool=attack.spool_down.spool() if attack and attack.spool_down else None,
    )
    factor = modded(1.0, Stat.FIRE_RATE, b)
    rate = effective_fire_rate(firing, factor)
    return Shot(
        hits, rate, factor, magazine, firing, ammo_cost is None, rockets, charges is not None
    )


def _clicked(weapon: Weapon, attack: Attack | None) -> bool:
    """Semi-auto, a click per shot: the attack's own trigger, else the gun's; beams never."""
    if attack is None:
        return weapon.trigger == FireTrigger.SEMI
    return (attack.trigger or weapon.trigger) == FireTrigger.SEMI and not attack.beam_ramp_start


def own_procs(hit: ModdedHit, attack: Attack | None) -> dict[DamageType, float]:
    """Expected damage-type procs of one shot part per shot: status chance by damage share
    plus the attack's forced procs, x multishot."""
    forced = (attack.forced_procs or []) if attack is not None else []
    each = expected_procs(hit.status_chance, proc_shares(hit.damage), forced)
    return {t: p * hit.multishot for t, p in each.items() if isinstance(t, DamageType)}

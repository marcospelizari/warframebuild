"""One WFCD attack as an `Attack`, with the wiki module's numbers for it."""

from typing import Any

from pydantic import ValidationError

from app.domain.damage.damage_type import DamageType
from app.domain.damage.direct_bonus import DirectBonus
from app.domain.weapons.kinds import ShotType
from app.gamedata.models import Attack, Falloff, SpoolDown
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wfcd import shot_type
from app.pipeline.sources.wiki.weapon_data import AttackData


def attack(
    a: dict[str, Any],
    weapon: str,
    extra: AttackData | None,
    direct: DirectBonus = DirectBonus.ADDING,
    beam_start: float | None = None,
    ticks: int = 1,
    spool: SpoolDown | None = None,
) -> Attack:
    known = {t.value for t in DamageType}
    unknown = set(a.get("damage", {})) - known
    if unknown:
        raise RefreshError(f"{weapon} / {a.get('name')}: unknown damage types {sorted(unknown)}")
    falloff = a.get("falloff")
    shot = shot_type(a.get("shot_type"), f"{weapon} / {a.get('name')}")
    try:
        return _model(a, falloff, extra, direct, beam_start, shot, ticks, spool)
    except ValidationError as error:
        raise RefreshError(f"{weapon} / {a.get('name')}: invalid values: {error}") from error


def _model(
    a: dict[str, Any],
    falloff: dict[str, Any] | None,
    extra: AttackData | None,
    direct: DirectBonus,
    beam_start: float | None,
    shot: ShotType | None,
    ticks: int,
    spool: SpoolDown | None,
) -> Attack:
    return Attack(
        name=a["name"],
        # WFCD uses speed 0 on DoT pseudo-attacks (e.g. Tysis "Corrosive DoT"): no own rate.
        fire_rate=a.get("speed") or None,
        critical_chance=a["crit_chance"] / 100,
        critical_multiplier=a["crit_mult"],
        status_chance=a["status_chance"] / 100,
        shot_type=shot,
        damage={DamageType(k): float(v) for k, v in a.get("damage", {}).items() if v},
        falloff=Falloff(**falloff) if falloff else None,
        charge_time=a.get("charge_time"),
        shot_speed=a.get("shot_speed"),
        forced_procs=extra.forced_procs if extra else None,
        burst_count=extra.burst_count if extra else None,
        burst_delay=extra.burst_delay if extra else None,
        ammo_cost=extra.ammo_cost if extra else None,
        multishot=extra.multishot if extra else None,
        extra_headshot=extra.extra_headshot if extra else None,
        parent=extra.parent if extra else None,
        ticks=ticks,
        beam_ramp_start=beam_start,
        trigger=extra.trigger if extra else None,
        spool_down=spool,
        direct_bonus=direct,
    )

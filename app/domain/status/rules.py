"""Status numbers per damage type (gamedata `status_rules.json`, built from reference/).

Each type's mechanic is code (`MECHANIC`); the numbers are data, checked against it. A build's stack
cap bonuses ("+1 max Puncture stacks") apply through `with_extra_stacks`.
"""

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.damage.damage_type import DamageType
from app.domain.status.blast import Detonation
from app.domain.status.debuffs import HeatStrip, Stacking
from app.domain.status.dot import Dot


class Mechanic(StrEnum):
    """What a status does in the combat model: one per damage type (`MECHANIC`)."""

    DAMAGE = "damage"  # damage only, or a debuff the model does not count
    STACKS = "stacks"  # a debuff counted by stacks
    DOT = "dot"  # each proc ticks on its own
    POOLED_DOT = "pooled_dot"  # stacks share one tick (Heat_Damage:66)
    # Same-moment contributions are one tick with one +1 (Calculation:625, :633)...
    SHARED_DOT = "shared_dot"
    # ...and every live instance ticks on the cloud's one clock (Calculation:631,
    # Gas_Damage:20, :44).
    CLOUD_DOT = "cloud_dot"
    DETONATION = "detonation"  # stacks burst at the cap and on death (Blast_Damage:23)


MECHANIC: dict[DamageType, Mechanic] = {
    DamageType.IMPACT: Mechanic.DAMAGE,
    DamageType.PUNCTURE: Mechanic.STACKS,
    DamageType.SLASH: Mechanic.DOT,
    DamageType.COLD: Mechanic.STACKS,
    DamageType.ELECTRICITY: Mechanic.SHARED_DOT,
    DamageType.HEAT: Mechanic.POOLED_DOT,
    DamageType.TOXIN: Mechanic.DOT,
    DamageType.BLAST: Mechanic.DETONATION,
    DamageType.CORROSIVE: Mechanic.STACKS,
    DamageType.GAS: Mechanic.CLOUD_DOT,
    DamageType.MAGNETIC: Mechanic.STACKS,
    DamageType.RADIATION: Mechanic.DAMAGE,
    DamageType.VIRAL: Mechanic.STACKS,
    DamageType.VOID: Mechanic.DAMAGE,
    DamageType.TAU: Mechanic.STACKS,  # Status Chance vulnerability (`debuffs.status_vulnerability`)
}
assert MECHANIC.keys() == set(DamageType), "every damage type has one mechanic"


def _with(*kinds: Mechanic) -> frozenset[DamageType]:
    return frozenset(t for t, m in MECHANIC.items() if m in kinds)


DOTS = _with(Mechanic.DOT, Mechanic.POOLED_DOT, Mechanic.SHARED_DOT, Mechanic.CLOUD_DOT)
STACKING = _with(Mechanic.STACKS)
POOLED = _with(Mechanic.POOLED_DOT)
SHARED_TICK = _with(Mechanic.SHARED_DOT, Mechanic.CLOUD_DOT)
ONE_CLOCK = _with(Mechanic.CLOUD_DOT)
# Types whose stack cap a build can raise: the stacking debuffs and the detonation.
CAPPED = _with(Mechanic.STACKS, Mechanic.DETONATION)


class StatusRule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    duration_s: Annotated[float, Field(gt=0)]  # one proc, x (1 + status duration)
    stacking: Stacking | None = None
    dot: Dot | None = None
    heat_strip: HeatStrip | None = None
    blast: Detonation | None = None
    area_radius_m: Annotated[float, Field(gt=0)] | None = None  # DoT ticks hit all within it
    instances_max: Annotated[int, Field(ge=1)] | None = None  # live DoT instances on a host


class StatusRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    types: dict[DamageType, StatusRule]

    @model_validator(mode="after")
    def _shape(self) -> "StatusRules":
        missing = sorted(set(DamageType) - self.types.keys())
        if missing:
            raise ValueError(f"no rule for {missing}")
        for t, rule in self.types.items():  # G143: the data agrees with each type's `MECHANIC`
            m = MECHANIC[t]
            if (rule.stacking is not None) != (m == Mechanic.STACKS):
                raise ValueError(f"{t}: stacking only (and always) on {sorted(STACKING)}")
            if (rule.dot is not None) != (t in DOTS):
                raise ValueError(f"{t}: dot only (and always) on {sorted(DOTS)}")
            if (rule.heat_strip is not None) != (t == DamageType.HEAT):
                raise ValueError(f"{t}: heat_strip only (and always) on heat")
            if (rule.blast is not None) != (m == Mechanic.DETONATION):
                raise ValueError(f"{t}: blast only (and always) on blast")
            if (rule.area_radius_m or rule.instances_max) and (rule.dot is None or t in POOLED):
                raise ValueError(f"{t}: area_radius_m and instances_max need an unpooled dot")
        return self

    def duration(self, t: DamageType) -> float:
        return self.types[t].duration_s

    def stacking(self, t: DamageType) -> Stacking:
        rule = self.types[t].stacking
        assert rule is not None  # validated
        return rule

    def dot(self, t: DamageType) -> Dot | None:
        return self.types[t].dot

    @property
    def heat_strip(self) -> HeatStrip:
        rule = self.types[DamageType.HEAT].heat_strip
        assert rule is not None  # validated
        return rule

    @property
    def blast(self) -> Detonation:
        rule = self.types[DamageType.BLAST].blast
        assert rule is not None  # validated
        return rule

    @property
    def area_ticks(self) -> dict[DamageType, float]:
        """DoT types whose ticks hit every enemy within their radius (m) of the host."""
        return {t: r.area_radius_m for t, r in self.types.items() if r.area_radius_m}

    @property
    def instances_max(self) -> dict[DamageType, int]:
        return {t: r.instances_max for t, r in self.types.items() if r.instances_max}

    def with_extra_stacks(self, extra: Mapping[DamageType, int]) -> "StatusRules":
        """These rules with each type's stack cap raised by `extra` (never below 0)."""
        if not any(extra.values()):
            return self
        types = dict(self.types)
        for t, n in extra.items():
            rule = types[t]
            if rule.stacking is not None:
                types[t] = rule.model_copy(update={"stacking": rule.stacking.with_cap(n)})
            elif rule.blast is not None:
                cap = max(1, rule.blast.cap + n)
                types[t] = rule.model_copy(
                    update={"blast": rule.blast.model_copy(update={"cap": cap})}
                )
        return self.model_copy(update={"types": types})

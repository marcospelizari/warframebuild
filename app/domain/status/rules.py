"""Status numbers per damage type (gamedata `status_rules.json`, built from reference/).

The combat model wires each mechanic to fixed types; the numbers are data. A build's stack
cap bonuses ("+1 max Puncture stacks") apply through `with_extra_stacks`.
"""

from collections.abc import Mapping
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.damage.damage_type import DamageType
from app.domain.status.blast import Detonation
from app.domain.status.debuffs import HeatStrip, Stacking
from app.domain.status.dot import Dot

# Debuffs the combat model counts by stacks.
STACKING = frozenset(
    {
        DamageType.PUNCTURE,
        DamageType.COLD,
        DamageType.CORROSIVE,
        DamageType.VIRAL,
        DamageType.MAGNETIC,
        DamageType.TAU,  # Status Chance vulnerability (`debuffs.status_vulnerability`)
    }
)
# DoT types whose stacks share one tick (Heat_Damage:66).
POOLED = frozenset({DamageType.HEAT})
# DoT types whose same-moment contributions are one tick with one +1 (Calculation:625, :633);
# Gas's live instances all tick on the cloud's one clock (Calculation:631, Gas_Damage:20, :44).
SHARED_TICK = frozenset({DamageType.GAS, DamageType.ELECTRICITY})
ONE_CLOCK = frozenset({DamageType.GAS})
# Types whose stack cap a build can raise: the stacking debuffs and Blast's detonation.
CAPPED = STACKING | {DamageType.BLAST}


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
        for t, rule in self.types.items():
            if (rule.stacking is not None) != (t in STACKING):
                raise ValueError(f"{t}: stacking only (and always) on {sorted(STACKING)}")
            if (rule.heat_strip is not None) != (t == DamageType.HEAT):
                raise ValueError(f"{t}: heat_strip only (and always) on heat")
            if (rule.blast is not None) != (t == DamageType.BLAST):
                raise ValueError(f"{t}: blast only (and always) on blast")
            if (rule.area_radius_m or rule.instances_max) and (rule.dot is None or t in POOLED):
                raise ValueError(f"{t}: area_radius_m and instances_max need an unpooled dot")
        ticking = POOLED | SHARED_TICK
        no_dot = sorted(t for t in ticking if self.types[t].dot is None)
        if no_dot:  # G143: the code's tick sets agree with the data
            raise ValueError(f"{no_dot}: POOLED and SHARED_TICK types need a dot")
        if POOLED & SHARED_TICK or not ONE_CLOCK <= SHARED_TICK:
            raise ValueError("POOLED and SHARED_TICK are apart, ONE_CLOCK inside SHARED_TICK")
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

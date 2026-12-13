"""Effect model: what one mod, arcane or set bonus does to a gun (Q8/R2, R6).

Values are fractions (+165% -> 1.65) except `multiply` factors (x1.55 -> 1.55)
and counts. How effects combine is the damage domain's job (step 4); this module
only describes them.
"""

from enum import StrEnum
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from app.domain.damage.damage_type import PHYSICAL_TYPES, DamageType
from app.domain.enemies.faction import Faction
from app.domain.weapons.forms import Form
from app.domain.weapons.kinds import FireTrigger


class Stat(StrEnum):
    DAMAGE = "damage"  # base damage (Serration)
    ELEMENT = "element"  # +X% of base as elemental `damage_type` (Hellfire)
    # +X% of base as the target faction's weakness element, never combined (Sentient
    # Incision); `damage_type` is set only in a fight, from the enemy's faction.
    WEAKNESS_ELEMENT = "weakness_element"
    PHYSICAL = "physical"  # +X% to the base's own Impact/Puncture/Slash only (Bore);
    # no effect when the gun has none of that type (saved Calculating_Bonuses)
    FACTION_DAMAGE = "faction_damage"  # vs `faction` (Bane, Expel)
    MULTISHOT = "multishot"
    FIRE_RATE = "fire_rate"
    CRITICAL_CHANCE = "critical_chance"
    CRITICAL_DAMAGE = "critical_damage"
    STATUS_CHANCE = "status_chance"
    STATUS_DURATION = "status_duration"
    STATUS_DAMAGE = "status_damage"  # Elementalist; with `damage_type`: that status only
    DIRECT_DAMAGE = "direct_damage"  # Galvanized: per status type on the target
    WEAK_POINT_DAMAGE = "weak_point_damage"
    WEAK_POINT_CRITICAL_CHANCE = "weak_point_critical_chance"
    HEADSHOT_MULTIPLIER = "headshot_multiplier"
    MAGAZINE_CAPACITY = "magazine_capacity"
    RELOAD_SPEED = "reload_speed"
    AMMO_EFFICIENCY = "ammo_efficiency"
    FORCED_PROC = "forced_proc"  # chance to add a `damage_type` proc (V8)
    # Chance a combined-element proc on a target holding its stacks adds a proc of one of
    # its parts (Primary Debilitate; rule in `status.split`)
    SPLIT_PROC = "split_proc"
    CRIT_TIER_UPGRADE = "crit_tier_upgrade"  # Vigilante set: chance to enhance a crit
    STATUS_STACK_CAP = "status_stack_cap"  # +N max stacks of `damage_type`'s status
    BLAST_RADIUS = "blast_radius"  # AoE radius (Firestorm "Blast Range"); primer only (G49)
    RANGE = "range"  # melee reach, m added (G96)
    INITIAL_COMBO = "initial_combo"  # combo points kept after a reset (Melee:696)
    SLAM_DAMAGE = "slam_damage"  # separate multiplier on slams (Melee:179)
    HEAVY_ATTACK_EFFICIENCY = "heavy_attack_efficiency"  # combo share kept (Melee_Combo:192)
    # Melee arcanes (G97), applied by the melee loadouts:
    EXTRA_HIT = "extra_hit"  # chance a base (tier-1) crit strikes again (Melee Duplicate)
    STATUS_SPREAD = "status_spread"  # elemental procs spread, value = radius m (Melee Influence)


HEAVY_ATTACK = "Heavy Attack"  # `Effect.class_values` key for melee heavy attacks and slams


class Operation(StrEnum):
    STACKING_MULTIPLY = "stacking_multiply"  # additive % within the stat's group
    MULTIPLY = "multiply"  # separate factor
    ADD = "add"  # flat, after % bonuses
    LOCK = "lock"  # "cannot be modified": the stat keeps its base value
    BASE = "base"  # added to the base value before % bonuses (Incarnon "Increase Base X")
    # Critical chance only: the modded value becomes Secondary Enervate's average final crit
    # chance (domain.damage.enervate).
    ENERVATE = "enervate"


class Trigger(StrEnum):
    ALWAYS = "always"
    ON_HIT = "on_hit"
    ON_CRIT = "on_crit"
    ON_NONCRIT = "on_noncrit"
    ON_NONCRIT_NO_STATUS = "on_noncrit_no_status"  # neither crit nor status proc
    ON_KILL = "on_kill"
    ON_HEADSHOT = "on_headshot"
    ON_HEADSHOT_KILL = "on_headshot_kill"
    ON_WEAK_POINT_HIT = "on_weak_point_hit"
    ON_WEAK_POINT_KILL = "on_weak_point_kill"
    ON_STATUS = "on_status"  # `trigger_damage_type` = that status only
    ON_RELOAD = "on_reload"
    ON_FIRE = "on_fire"  # each shot fired (Incarnon "On Firing: ... Stacks up to Nx")
    ON_ABILITY_CAST = "on_ability_cast"
    ON_MELEE_KILL = "on_melee_kill"
    FIRST_SHOT = "first_shot"  # first shot in the magazine
    WARFRAME_SHIELDS = "warframe_shields"  # per current Warframe shields (Melee Retaliation)
    NEXT_HEAVY_ATTACK = "next_heavy_attack"  # normal hits charge a heavy attack (Melee Animosity)


# Forced procs the combat timeline models; any other trigger would be dropped there.
_PROC_TRIGGERS = frozenset({Trigger.ALWAYS, Trigger.ON_CRIT, Trigger.ON_STATUS})
# Kill triggers, one owner (G151): any weapon's kills fire `KILL`; a melee weapon's kills are
# melee kills too (Berserker Fury), so they fire every one, `ANY_KILL`.
KILL = frozenset({Trigger.ON_KILL, Trigger.ON_HEADSHOT_KILL, Trigger.ON_WEAK_POINT_KILL})
HEAD_KILL = frozenset({Trigger.ON_HEADSHOT_KILL, Trigger.ON_WEAK_POINT_KILL})
ANY_KILL = KILL | {Trigger.ON_MELEE_KILL}


class Support(StrEnum):
    FULL = "full"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"


class FireRateBoost(BaseModel):
    """`factor` x value while the modded fire rate is below `below` (Internal Bleeding:
    "x2 when Fire Rate is below 2.5"; exactly 2.5 gets no boost, saved Internal_Bleeding)."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    below: Annotated[float, Field(gt=0)]
    factor: Annotated[float, Field(gt=0)]


class When(BaseModel):
    """When an effect is on (decided by `conditions.applies`)."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    trigger: Trigger = Trigger.ALWAYS
    trigger_damage_type: DamageType | None = None  # on_status: that status only
    while_aiming: bool = False
    duration_s: Annotated[float, Field(gt=0)] | None = None
    chance: Annotated[float, Field(gt=0, le=1)] = 1.0  # chance the trigger grants it
    # Only against a target with at least these Cold stacks (Melee Careen's frozen targets).
    target_cold_stacks: Annotated[float, Field(gt=0)] | None = None
    single_target: bool = True  # False: off in a Single-target fight (kill stacks, G100)
    # Warframe state the effect needs ("Overshields"): counted only in the frame build (G118).
    frame: str | None = None
    # Stacks lost on every reload (Blazing Barrel): built up over each magazine.
    resets_on_reload: bool = False
    # Incarnon perk line for one form only (None: both); "incarnon" base lines reach only the
    # form's main part.
    form: Form | None = None

    @model_validator(mode="after")
    def _shape(self) -> "When":
        if (self.trigger_damage_type is not None) and self.trigger != Trigger.ON_STATUS:
            raise ValueError("trigger_damage_type only on on_status")
        if not self.single_target and self.trigger not in ANY_KILL:
            raise ValueError("single_target false only on kill triggers")
        if self.resets_on_reload and self.trigger in (Trigger.ALWAYS, Trigger.ON_RELOAD):
            raise ValueError("resets_on_reload only on stacks built while firing")
        return self

    @model_serializer(mode="wrap")
    def _dump(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """`resets_on_reload` and `form` written only when set: other effects' data stays."""
        out: dict[str, Any] = handler(self)
        if not self.resets_on_reload:
            out.pop("resets_on_reload", None)
        if self.form is None:
            out.pop("form", None)
        return out


class Per(BaseModel):
    """What one effect's value scales with."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    max_stacks: Annotated[int, Field(ge=1)] = 1
    # Once per status type on the target (Galvanized: "+40% Direct Damage per Status Type
    # affecting the target").
    status_type: bool = False
    combo: bool = False  # once per combo multiplier (Blood Rush, Weeping Wounds; Melee:551)
    # Per 1.0 of this type's share x the modded status chance (Melee Doughty), then rounded
    # to `decimals` and capped at `cap`.
    status_chance: DamageType | None = None
    decimals: Annotated[int, Field(ge=0)] | None = None
    cap: Annotated[float, Field(gt=0)] | None = None

    @model_validator(mode="after")
    def _shape(self) -> "Per":
        if self.status_chance is None and (self.decimals is not None or self.cap is not None):
            raise ValueError("decimals and cap only with status_chance")
        return self


class Effect(BaseModel):
    """What it changes (stat, value, operation, type), `when` it is on, what it scales `per`."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    stat: Stat
    value: float  # sign kept: -15% Damage -> -0.15
    operation: Operation = Operation.STACKING_MULTIPLY
    damage_type: DamageType | None = None
    faction: Faction | None = None
    # Value per `WeaponType` where it differs ("x2 for Bows" -> {"Bow": 2 * value}); for
    # melee, per attack kind ("x2 for Heavy Attacks" -> {HEAVY_ATTACK: 2 * value}).
    class_values: dict[str, float] = Field(default_factory=dict)
    fire_rate_boost: FireRateBoost | None = None
    when: When = When()
    per: Per = Per()

    @property
    def after_hit(self) -> bool:
        """Applied to the modded hit, not with the mods: it scales with the hit's own stats
        or counts only against some targets (`melee.arcanes.armed`)."""
        return self.per.status_chance is not None or self.when.target_cold_stacks is not None

    @model_validator(mode="after")
    def _shape(self) -> "Effect":
        needs_type = self.stat in (
            Stat.ELEMENT,
            Stat.PHYSICAL,
            Stat.FORCED_PROC,
            Stat.STATUS_STACK_CAP,
        )
        typed = self.damage_type is not None
        optional_type = self.stat in (Stat.STATUS_DAMAGE, Stat.WEAKNESS_ELEMENT)
        if needs_type != typed and not (optional_type and typed):
            raise ValueError(f"{self.stat}: damage_type {'required' if needs_type else 'unused'}")
        if self.stat == Stat.PHYSICAL and self.damage_type not in PHYSICAL_TYPES:
            raise ValueError("physical: damage_type must be impact, puncture or slash")
        if self.stat == Stat.ELEMENT and self.damage_type in PHYSICAL_TYPES:
            raise ValueError("element: physical types use stat physical")
        if (self.stat == Stat.FACTION_DAMAGE) != (self.faction is not None):
            raise ValueError("faction only (and always) on faction_damage")
        if self.stat == Stat.FORCED_PROC and self.when.trigger not in _PROC_TRIGGERS:
            raise ValueError("forced_proc: trigger must be always, on_crit or on_status")
        if self.stat == Stat.SPLIT_PROC and (
            self.when.trigger != Trigger.ON_STATUS or self.when.trigger_damage_type is not None
        ):
            raise ValueError("split_proc: trigger must be on_status, any type")
        if self.operation == Operation.ENERVATE and self.stat != Stat.CRITICAL_CHANCE:
            raise ValueError("enervate: stat must be critical_chance")
        if self.stat == Stat.STATUS_STACK_CAP and self.operation != Operation.ADD:
            raise ValueError("status_stack_cap: operation must be add")
        if self.fire_rate_boost is not None and self.stat != Stat.FORCED_PROC:
            raise ValueError("fire_rate_boost only on forced_proc")
        if self.per.status_type and self.stat != Stat.DIRECT_DAMAGE:
            raise ValueError("per.status_type only on direct_damage")
        add_crit = (Stat.CRITICAL_DAMAGE, Operation.ADD)
        if self.per.status_chance is not None and (self.stat, self.operation) != add_crit:
            raise ValueError("per.status_chance only on critical_damage add")
        on_target = (add_crit, (Stat.DAMAGE, Operation.MULTIPLY))
        if self.when.target_cold_stacks is not None and (
            (self.stat, self.operation) not in on_target or self.per.status_chance is not None
        ):
            raise ValueError("when.target_cold_stacks only on damage multiply, critical_damage add")
        return self


class Parsed(BaseModel):
    """Parser result for one entry: effects, plus the damage-related text it could not model."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    effects: list[Effect] = Field(default_factory=list)
    unparsed: list[str] = Field(default_factory=list)  # damage-related lines not modelled
    requires_trigger: FireTrigger | None = None  # the trigger the mod is limited to (SEMI)

    @property
    def support(self) -> Support:
        if not self.unparsed:
            return Support.FULL
        return Support.PARTIAL if self.effects else Support.UNSUPPORTED

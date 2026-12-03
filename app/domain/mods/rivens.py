"""Riven trait values (saved Riven_Mods:997-1019, PLAN G95)."""

from enum import StrEnum

from app.domain.mods.effects import Effect, Stat


class TraitValue(StrEnum):
    """How a trait's value reads in game (Riven_Mods:1019)."""

    PERCENT = "percent"  # +101.2% Critical Damage: 100 x value
    FACTOR = "factor"  # x1.27 Damage to Corpus: x(1 + value)
    PLAIN = "plain"  # +3.2 Punch Through: the value


def trait_value(
    coefficient: float,
    scale: float,
    rank: int,
    disposition: float,
    factor: float,
    roll: float = 1.0,
) -> float:
    """`v = b x scale x (rank + 1) x disposition x factor x roll`; `roll` 0.9-1.1 (1: the
    average roll). A curse has a negative `factor`, so its value is negative."""
    return coefficient * scale * (rank + 1) * disposition * factor * roll


def at_value(unit: Effect, value: float) -> Effect:
    """An effect parsed at one unit of value (+100%, faction x2) at `value`: percentages
    scale with it, faction damage is x(1 + value) (Riven_Mods:1019)."""
    if unit.stat == Stat.FACTION_DAMAGE:
        return unit.model_copy(update={"value": 1 + value * (unit.value - 1)})
    return unit.model_copy(
        update={
            "value": unit.value * value,
            "class_values": {k: v * value for k, v in unit.class_values.items()},
        }
    )


def shown(name: str, kind: TraitValue, value: float) -> str:
    """The trait as the game shows it: `+101.2% Critical Damage`, `x1.27 Damage to Corpus`,
    `+3.2 Punch Through`."""
    if kind == TraitValue.PERCENT:
        return f"{100 * value:+.1f}".removesuffix(".0") + f"% {name}"
    if kind == TraitValue.FACTOR:
        return f"x{1 + value:.2f} {name}"
    return f"{value:+.1f} {name}"

"""Riven trait values (saved Riven_Mods:997-1019, PLAN G95)."""

from app.domain.effects import Effect, Stat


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


def shown(text: str, value: float) -> str:
    """The trait as the game shows it: percentages as 100 x value, faction damage as
    x(1 + value), anything else (Punch Through) as the value (Riven_Mods:1019)."""
    if "|val|%" in text:
        return text.replace("|val|", f"{100 * value:+.1f}".removesuffix(".0"), 1)
    if "Damage to" in text:
        return text.replace("|val|", f"x{1 + value:.2f}", 1)
    return text.replace("|val|", f"{value:+.1f}", 1)


def trait_name(text: str) -> str:
    """The trait without its value: `|val|% Critical Chance` -> `Critical Chance`."""
    return text.replace("|val|%", "").replace("|val|", "").strip()

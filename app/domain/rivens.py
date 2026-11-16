"""Riven trait values (saved Riven_Mods:997-1016, PLAN G95)."""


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

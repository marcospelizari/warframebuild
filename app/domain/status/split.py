"""Split procs (Primary Debilitate, saved Primary_Debilitate:2, :10-20, :31-32): a proc of a
combined element on a target that already holds `SPLIT_AT` stacks of it has the arcane's
chance to add one proc of one of the element's two parts, as its own damage instance, at
most once per projectile."""

from app.domain.damage.damage_type import DamageType
from app.domain.damage.elements import PARTS

SPLIT_AT = 10.0  # stacks of the combined status on the target ("10 stacks or more")
COMBINED = tuple(PARTS)  # the elements whose procs can split


def split_chances(chance: float, element: DamageType) -> dict[DamageType, float]:
    """Chance of each part's proc per triggering proc. The page does not say which part is
    picked: taken as even, half the chance each."""
    return {part: chance / 2 for part in PARTS[element]}

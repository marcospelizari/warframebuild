"""Incarnon forms (PLAN G151: one owner). A gun or melee weapon fires its `normal` form or
its Incarnon Form; a perk acts in one of them or in `both`."""

from typing import Final, Literal

Form = Literal["normal", "incarnon"]
PerkForm = Literal["both", Form]
NORMAL: Final = "normal"
INCARNON: Final = "incarnon"
BOTH: Final = "both"

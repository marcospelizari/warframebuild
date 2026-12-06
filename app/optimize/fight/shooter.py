"""What the conditions and the combat timeline read from a build: a gun `Loadout` or a melee
loadout (G96)."""

import math
from typing import Protocol

from app.domain.damage.hit import Bonus
from app.domain.mods.conditions import KillTimes
from app.domain.mods.effects import Trigger
from app.domain.weapons.class_mechanics import sniper_combo_multiplier
from app.gamedata.models import Effects, Headshot
from app.optimize.fight.shot import Part, Shot


class Shooter(Protocol):
    @property
    def parts(self) -> list[Part]: ...

    @property
    def mark(self) -> Headshot | None: ...  # aimed at heads

    @property
    def named(self) -> list[tuple[str, Effects]]: ...  # entries in slot order

    @property
    def value_class(self) -> str: ...  # `Effect.class_values` key of these hits

    @property
    def kill_triggers(self) -> frozenset[Trigger]: ...  # triggers its kills meet

    @property
    def head_fill(self) -> bool: ...  # gauge-filling shots land on heads (weak-point gauge)

    @property
    def fight_start(self) -> bool: ...  # Start of a fight: no stacks from earlier (G109)

    @property
    def kill_times(self) -> KillTimes | None: ...  # set kill stacks; None: at max (G154)

    @property
    def beam_ramp_start(self) -> float | None: ...

    @property
    def sniper_combo_min(self) -> int | None: ...

    def aimed(self) -> list[tuple[str, Effects]]: ...

    def shot(self, b: list[Bonus]) -> Shot: ...


def sniper_combo(shooter: Shooter, hits: float) -> float:
    """Sniper combo multiplier after `hits`; builds only while scoped (Sniper_Rifle)."""
    minimum = shooter.sniper_combo_min
    if not minimum or shooter.mark is None:
        return 1.0
    return sniper_combo_multiplier(math.floor(hits + 1e-9), minimum)

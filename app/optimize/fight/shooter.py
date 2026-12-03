"""What the conditions and the combat timeline read from a build: a gun `Loadout` or a melee
loadout (G96)."""

from typing import Protocol

from app.domain.effects import Trigger
from app.domain.hit import AttackStats, Bonus
from app.gamedata.models import Attack, Effects, Headshot
from app.optimize.fight.shot import Shot


class Shooter(Protocol):
    @property
    def parts(self) -> list[tuple[AttackStats, Attack | None]]: ...

    @property
    def mark(self) -> Headshot | None: ...  # aimed at heads

    @property
    def named(self) -> list[tuple[str, Effects]]: ...  # entries in slot order

    @property
    def value_class(self) -> str: ...  # `Effect.class_values` key of these hits

    @property
    def kill_triggers(self) -> frozenset[Trigger]: ...  # triggers its kills meet

    @property
    def fight_start(self) -> bool: ...  # Start of a fight: no stacks from earlier (G109)

    @property
    def beam_ramp_start(self) -> float | None: ...

    @property
    def sniper_combo_min(self) -> int | None: ...

    def aimed(self) -> list[tuple[str, Effects]]: ...

    def shot(self, b: list[Bonus]) -> Shot: ...

"""Combat score of one melee build against the representative enemies (PLAN G96, M-c3).

The gun model on normal hits: one hit every 1 / attack speed from the first interval, no
magazine and no reload, the same status, DoT, debuff and condition rules, scored like guns
(`optimize.combat`) on one target. The combo multiplier does not multiply normal attacks
(Melee_Combo:13); effects per combo count at the max multiplier (`melee_loadout`).

Crowd (G96 Q7-Q10): each swing reaches a frontal half circle of the weapon's range plus the
build's Range bonuses (metres), so it hits N = density x pi r² / 2 enemies, between 1 and the
cap (the Primer's crowd density and cap, `optimize.primer`). Follow-through gives the n-th of
them FT^(n-1) of the damage: (1 - FT^N) / (1 - FT) in total (Melee:825-835; N need not be a
whole number). Score = the single-target score (average kill time) / that total: kill time per
enemy-equivalent of damage, so wider reach and follow-through rank higher.
"""

from dataclasses import dataclass

from app.domain.effects import Stat
from app.domain.melee import enemies_hit, follow_through_total, swing_area
from app.domain.stats import modded
from app.domain.status_rules import StatusRules
from app.gamedata.enemies import Enemy, FactionModifiers
from app.optimize.combat import Combat, Horizon, combat
from app.optimize.loadout import bonuses
from app.optimize.melee_loadout import MeleeLoadout
from app.optimize.primer import DENSITY, MAX_PRIMED


@dataclass(frozen=True)
class MeleeCombat:
    single: Combat  # one target
    reach: float  # m, after Range bonuses
    enemies: float  # expected enemies hit per swing
    share: float  # damage over them, in first-enemy units (follow-through)

    @property
    def score(self) -> float:
        """Average kill time over the follow-through-weighted crowd (lower is better)."""
        return self.single.score / self.share


def reach(lo: MeleeLoadout) -> float:
    """Weapon range + flat Range bonuses (unconditional and melee-kill stacks at max, G78)."""
    b = bonuses(lo.value_class, [e for _, e in lo.named], triggers=lo.kill_triggers)
    return modded(lo.weapon.range, Stat.RANGE, b)


def swing_crowd(lo: MeleeLoadout) -> tuple[float, float, float]:
    """(reach, enemies hit, follow-through damage total) of one normal swing."""
    r = reach(lo)
    n = enemies_hit(DENSITY, swing_area(r), MAX_PRIMED)
    return r, n, follow_through_total(lo.weapon.follow_through, n)


def melee_combat(
    lo: MeleeLoadout,
    enemies: list[Enemy],
    factions: list[FactionModifiers],
    rules: StatusRules,
    horizon: Horizon | None = None,
) -> MeleeCombat:
    r, n, share = swing_crowd(lo)
    return MeleeCombat(combat(lo, enemies, factions, rules, horizon), r, n, share)

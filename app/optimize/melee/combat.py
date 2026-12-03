"""Combat score of one melee build against the representative enemies (PLAN G96, M-c3).

The gun model on normal hits: one hit every 1 / attack speed from the first interval, no
magazine and no reload, the same status, DoT, debuff and condition rules, scored like guns
(`fight.combat`) on one target. The combo multiplier does not multiply normal attacks
(Melee_Combo:13); effects per combo count at the max multiplier (`melee.loadout`).

Crowd (G96 Q7-Q10): each swing reaches a frontal half circle of the weapon's range plus the
build's Range bonuses (metres), so it hits N = density x pi r² / 2 enemies, between 1 and the
cap (the Primer's crowd density and cap, `domain.crowd`). Follow-through gives the n-th of
them FT^(n-1) of the damage: (1 - FT^N) / (1 - FT) in total (Melee:825-835; N need not be a
whole number). Score = the single-target score (average kill time) / that total: kill time per
enemy-equivalent of damage, so wider reach and follow-through rank higher.

Melee Influence (G97): its spread reaches every enemy within its range of each struck enemy
(Melee_Influence:39, :44), M = density x pi R² of them with the same cap. The M - N not
struck take only the spread, from every struck enemy's hit, scored on a spread-only shot.
Score = 1 / (share / single score + (M - N) / spread-only score): kill time per
enemy-equivalent over the struck and the reached enemies.
"""

import math
from dataclasses import dataclass, replace

from app.domain.enemies.crowd import DENSITY, MAX_PRIMED
from app.domain.mods.effects import Stat
from app.domain.mods.stats import modded
from app.domain.status.rules import StatusRules
from app.domain.weapons.melee import disc_area, enemies_hit
from app.gamedata.enemies import Enemy, FactionModifiers
from app.optimize.fight.combat import Combat, Horizon, combat
from app.optimize.fight.conditions import resolve
from app.optimize.melee.arcanes import spread_radius
from app.optimize.melee.loadout import MeleeLoadout, swing


@dataclass(frozen=True)
class MeleeCombat:
    single: Combat  # one target
    reach: float  # m, after Range bonuses
    enemies: float  # expected enemies hit per swing
    share: float  # damage over them, in first-enemy units (follow-through)
    reached: float = 0.0  # enemies not struck that Melee Influence's spread reaches
    spread: Combat | None = None  # one of them, taking only the spread

    @property
    def score(self) -> float:
        """Average kill time over the follow-through-weighted crowd and the enemies the
        spread reaches (lower is better). Struck enemies also take the spread, so the part of
        them follow-through leaves out (enemies - share) counts at the spread-only rate."""
        if self.spread is None:
            return self.single.score / self.share
        rest = self.reached + max(0.0, self.enemies - self.share)
        return 1 / (self.share / self.single.score + rest / self.spread.score)


def reach(lo: MeleeLoadout) -> float:
    """Weapon range + flat Range bonuses as resolved: unconditional, melee-kill stacks at max
    (G78), status-triggered ones at their steady stacks (Spring-Loaded Blade, G104)."""
    return modded(lo.weapon.range, Stat.RANGE, list(resolve(lo, False).bonuses))


def swing_crowd(lo: MeleeLoadout) -> tuple[float, float, float]:
    """(reach, enemies hit, follow-through damage total) of one normal swing."""
    r = reach(lo)
    return r, *swing(lo.weapon, r)


def melee_combat(
    lo: MeleeLoadout,
    enemies: list[Enemy],
    factions: list[FactionModifiers],
    rules: StatusRules,
    horizon: Horizon | None = None,
    spread_horizon: Horizon | None = None,
) -> MeleeCombat:
    r, n, share = swing_crowd(lo)
    single = combat(lo, enemies, factions, rules, horizon)
    extra = reached(lo, n)
    if extra <= 0:
        return MeleeCombat(single, r, n, share)
    spread = combat(replace(lo, spread_only=True), enemies, factions, rules, spread_horizon)
    return MeleeCombat(single, r, n, share, extra, spread)


def reached(lo: MeleeLoadout, struck: float) -> float:
    """Enemies in Melee Influence's range that the swing does not strike; 0 when no spread
    part deals damage (no Influence, no spread element, no Electricity proc)."""
    radius = spread_radius(lo.named)
    if not radius or not lo.spread:
        return 0.0
    only = resolve(replace(lo, spread_only=True), False).shot.hits[lo.spread_at()]
    if not any(h.multishot * math.fsum(h.damage.values()) > 0 for h in only):
        return 0.0
    return max(0.0, enemies_hit(DENSITY, disc_area(radius), MAX_PRIMED) - struck)

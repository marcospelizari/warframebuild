"""Combat score of one melee build against the representative enemies (PLAN G96, M-c2).

The gun model on normal hits: one hit every 1 / attack speed from the first interval, no
magazine and no reload, single target, the same status, DoT, debuff and condition rules,
scored like guns (`optimize.combat`). Crowd and follow-through come in M-c3; the combo
multiplier and effects per combo are not counted yet (`melee_loadout`).
"""

from app.domain.status_rules import StatusRules
from app.gamedata.enemies import Enemy, FactionModifiers
from app.optimize.combat import Combat, Horizon, combat
from app.optimize.melee_loadout import MeleeLoadout


def melee_combat(
    lo: MeleeLoadout,
    enemies: list[Enemy],
    factions: list[FactionModifiers],
    rules: StatusRules,
    horizon: Horizon | None = None,
) -> Combat:
    return combat(lo, enemies, factions, rules, horizon)

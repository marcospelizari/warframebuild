"""Melee in-game test prediction (wiki TESTS.md): arsenal, per-hit numbers on the enemy at
combo x1 and at max, Start / Stacked time to kill one enemy, and the swing's crowd."""

import math
from dataclasses import replace

from app.domain.damage.crit import tier_multiplier
from app.domain.enemies.combat import armor_reduction
from app.domain.mods.auras import Aura
from app.domain.mods.effects import Stat
from app.domain.mods.stats import modded
from app.gamedata.enemies import Enemy
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.store import GameData
from app.optimize.fight.conditions import resolve
from app.optimize.fight.loadout import BuildError
from app.optimize.melee.combat import melee_combat
from app.optimize.melee.incarnon import chosen, form_entries
from app.optimize.melee.loadout import MeleeLoadout, melee_loadout
from app.pipeline.predict import (
    Phase,
    Prediction,
    Request,
    find_arcane,
    find_mod,
    only,
    weakened,
)

FORM = "melee"


def is_melee(data: GameData, name: str) -> bool:
    return any(w.name == name for w in data.melee)


def predict(data: GameData, req: Request) -> Prediction:
    """`data` already at the wanted level (`predict.at_level`). Start: combo x1, kill stacks
    at 0; Stacked: max combo, kill stacks held (as the site's melee builds)."""
    if req.share is not None:
        raise BuildError("unsupported_share", "--share is for guns", "share")
    weapon = only([w for w in data.melee if w.name == req.weapon], "weapon", req.weapon)
    mods = [find_mod(data, weapon, n) for n in req.mods]
    exilus = find_mod(data, weapon, req.exilus) if req.exilus else None
    arcane = find_arcane(data, weapon, req.arcane) if req.arcane else None
    form = form_entries(weapon, chosen(weapon, req.perks))
    rules = data.melee_rules

    def at(combo: float, held: bool, in_form: bool = True) -> MeleeLoadout:
        lo = melee_loadout(
            weapon,
            mods,
            req.bonus,
            arcane,
            data.set_by_id,
            exilus,
            combo=combo,
            arcanes=rules.arcanes,
            incarnon=form if in_form else [],
        )
        return replace(lo, kills_held=held)

    enemy = weakened(
        only([e for e in data.enemies if e.name == req.enemy], "enemy", req.enemy),
        _enemy_aura(data, req.aura),
    )
    top = rules.combo.max_multiplier
    start, stacked = at(1.0, False), at(top, True)
    phases, details = [], []
    for name, lo in (
        ("Start (combo x1, 0 kill stacks)", start),
        (f"Stacked (combo x{top:g})", stacked),
    ):
        mc = melee_combat(lo, [enemy], data.factions, data.status_rules)
        o = mc.single.enemies[0].outcome
        phases.append(Phase(name, FORM, o.ttk, o.removed))
        details.append(_hit_line(name.split(" (")[0], lo, enemy, data))
    details.append(
        f"swing: reach {mc.reach:.1f} m, {mc.enemies:.1f} enemies struck, Melee Influence "
        f"reaches {mc.reached:.1f} more (crowd density assumption)"
    )
    arsenal = _arsenal(weapon, at(1.0, False, in_form=False))
    return Prediction(weapon.name, enemy.level, enemy.name, arsenal, phases, details)


def _arsenal(weapon: MeleeWeapon, lo: MeleeLoadout) -> list[str]:
    """Normal attack, unconditional bonuses at combo x1, out of Incarnon form: what the
    arsenal screen shows (Praedos 2026-11-28: 1.81 attack speed, 5.5 m without the form's
    +40% and +3 m); the fight phases count the form."""
    bonus = lo.body_bonuses()
    shot = lo.shot(bonus)
    h = shot.hits[0]
    lines = [f"{t.value}: {v:,.1f}" for t, v in h.arsenal_damage.items()]
    lines.append(f"total: {math.fsum(h.arsenal_damage.values()):,.1f}")
    lines += [
        f"critical chance: {h.critical_chance:.1%}",
        f"critical damage: {h.critical_multiplier:.1f}x",
        f"status: {h.status_chance:.1%}",
        f"attack speed: {weapon.attack_speed * shot.rate_factor:.2f}",
        f"range: {modded(weapon.range, Stat.RANGE, bonus):.1f} m",
    ]
    return lines


def _hit_line(label: str, lo: MeleeLoadout, enemy: Enemy, data: GameData) -> str:
    """One struck hit on the enemy's body, no status on it, conditions at that combo: what
    the damage numbers show before Condition Overload-like per-status bonuses."""
    h = resolve(lo, False).shot.hits[0]
    mods = next((f.modifiers for f in data.factions if f.faction == enemy.faction), {})
    through = 1 - armor_reduction(enemy.armor)
    white = math.fsum(v * mods.get(t, 1.0) for t, v in h.damage.items()) * through
    c, m = h.critical_chance, h.critical_multiplier
    tiers = ", ".join(
        f"tier {k} {white * tier_multiplier(k, m):,.0f}"
        for k in range(max(1, math.floor(c)), math.floor(c) + 2)
    )
    return f"{label} hit: crit {c:.0%} x{m:.2f}; body, no status: non-crit {white:,.0f}, {tiers}"


def _enemy_aura(data: GameData, name: str | None) -> Aura | None:
    """Melee takes enemy-change auras only (Corrosive Projection); gun auras do not fit."""
    if name is None:
        return None
    fits = [a for a in data.auras.auras if a.name == name and a.effect is None]
    return only(fits, "aura", name)

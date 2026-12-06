"""In-game test prediction (wiki TESTS.md): one build's arsenal numbers and its Start / Stacked
time to kill one enemy at a chosen level, to compare with a recorded clip."""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import CAP_S
from app.domain.mods.auras import Aura
from app.domain.mods.effects import Support
from app.domain.weapons.forms import NORMAL, Form
from app.gamedata.enemies import Enemy
from app.gamedata.models import Arcane, Effects, Mod, Weapon
from app.gamedata.store import GameData
from app.optimize.fight import combat
from app.optimize.fight.candidates import Slotted
from app.optimize.fight.conditions import resolve
from app.optimize.fight.evaluate import Evaluation, evaluate_loadout
from app.optimize.fight.loadout import BuildError, Loadout, check, loadout
from app.optimize.fight.timeline.cycle import cycle
from app.pipeline.build import build_enemies
from app.pipeline.sources.wiki import local as wiki_local


@dataclass(frozen=True)
class Request:
    weapon: str  # display name
    mods: Sequence[str]  # names, slot order
    exilus: str | None = None
    arcane: str | None = None
    perks: Sequence[str] = ()
    bonus: DamageType | None = None
    share: float | None = None  # bonus element share, e.g. 0.57 (default: the max)
    level: int | None = None  # default: the dataset's level
    enemy: str = "Heavy Gunner"
    aura: str | None = None  # the frame's aura (Corrosive Projection lowers armor)


@dataclass(frozen=True)
class Phase:
    name: str
    form: str
    ttk: float | None  # None: alive at the 10 s cap
    removed: float  # share of shield + health removed by the kill or the cap


@dataclass(frozen=True)
class Prediction:
    weapon: str
    level: int
    enemy: str
    arsenal: list[str]
    phases: list[Phase]
    details: list[str] = field(default_factory=list)  # extra lines (melee hits, crowd)


def at_level(data: GameData, raw_dir: Path, reference_dir: Path, level: int) -> GameData:
    titles = {p.stem: p.title for p in wiki_local.pages(reference_dir)}
    enemies, factions = build_enemies(raw_dir, reference_dir, titles, level)
    return replace(data, enemies=enemies, factions=factions)


def predict(data: GameData, req: Request) -> Prediction:
    """`data` already at the wanted level (`at_level`)."""
    weapon = only([w for w in data.weapons if w.name == req.weapon], "weapon", req.weapon)
    mods = [find_mod(data, weapon, n) for n in req.mods]
    exilus = find_mod(data, weapon, req.exilus) if req.exilus else None
    arcane = find_arcane(data, weapon, req.arcane) if req.arcane else None
    incarnon = data.incarnon_by_id.get(weapon.unique_name)
    aura = _aura(data, weapon, req.aura) if req.aura else None

    def build(form: Form | None) -> Loadout:
        return loadout(
            weapon,
            mods,
            req.bonus,
            incarnon,
            req.perks,
            form,
            arcane,
            data.set_by_id,
            exilus,
            req.share,
        )

    # The aura acts in the fight, not on the arsenal screen.
    stacked = _with_aura(build(None), aura)
    start = replace(_with_aura(build(NORMAL), aura), kills_held=False)
    enemy = weakened(
        only([e for e in data.enemies if e.name == req.enemy], "enemy", req.enemy), aura
    )
    phases = [
        Phase(name, lo.form, *_ttk(lo, data, enemy))
        for name, lo in (("Start (0 kill stacks, normal form)", start), ("Stacked", stacked))
    ]
    details = _cycle(stacked)
    return Prediction(
        weapon.name, enemy.level, enemy.name, _arsenal(build(NORMAL)), phases, details
    )


def _cycle(lo: Loadout) -> list[str]:
    """The Stacked fight's Incarnon switches (`timeline.cycle`), to compare with the clip."""
    plan = cycle(lo, resolve(lo, False), CAP_S, None)
    gauge = lo.fired.gauge
    if plan is None or gauge is None:
        return []
    line = f"Incarnon gauge: {gauge.hits} {gauge.kind} hits ({gauge.source})"
    if plan.fill and plan.period:
        line += f", {plan.fill} normal shots fill it, cycle {plan.period:.2f} s"
    return [line]


def _ttk(lo: Loadout, data: GameData, enemy: Enemy) -> tuple[float | None, float]:
    o = combat.combat(lo, [enemy], data.factions, data.status_rules).enemies[0].outcome
    return o.ttk, o.removed


def _with_aura(lo: Loadout, aura: Aura | None) -> Loadout:
    """A gun-effect aura joins the build after its mods (as `optimize.advice.auras`)."""
    if aura is None or aura.effect is None:
        return lo
    entry = Effects(support=Support.FULL, effects=[aura.effect], unparsed=[])
    return replace(lo, named=[*lo.named, (aura.name, entry)])


def weakened(enemy: Enemy, aura: Aura | None) -> Enemy:
    """An enemy-change aura lowers armor and shields (as `optimize.advice.auras`)."""
    if aura is None:
        return enemy
    kept = {"armor": enemy.armor * aura.armor_kept, "shield": enemy.shield * aura.shield_kept}
    return enemy.model_copy(update=kept)


def _aura(data: GameData, weapon: Weapon, name: str) -> Aura:
    fits = [a for a in data.auras.for_weapon(weapon.weapon_type) if a.name == name]
    return only(fits, "aura", name)


def _arsenal(lo: Loadout) -> list[str]:
    """Normal-form arsenal lines, as on the clip's first frame."""
    ev = evaluate_loadout(lo)
    h = ev.hit
    lines = [f"{t.value}: {v:,.1f}" for t, v in h.arsenal_damage.items()]
    lines.append(f"total: {math.fsum(h.arsenal_damage.values()):,.1f}")
    lines += [
        f"critical chance: {h.critical_chance:.1%}",
        f"critical damage: {h.critical_multiplier:.1f}x",
        f"status: {h.status_chance:.1%}",
        f"multishot: {h.multishot:.1f}",
        *_fire_rate(ev),
        f"magazine: {ev.magazine:g}" if ev.magazine is not None else "magazine: -",
        f"reload: {ev.reload_time:.2f} s",
    ]
    if ev.bonus_element:
        lines.insert(0, f"bonus {ev.bonus_element[0].value}: {ev.bonus_element[1]:.1%}")
    return lines


def _fire_rate(ev: Evaluation) -> list[str]:
    """Charge guns: charge time and the Fire Rate stat, as the arsenal shows them; then the
    shots/s they give."""
    if ev.charge_time is None or ev.fire_rate_stat is None:
        return [f"fire rate: {ev.fire_rate:.2f}"]
    return [
        f"charge time: {ev.charge_time:.2f} s",
        f"fire rate: {ev.fire_rate_stat:.2f} ({ev.fire_rate:.2f} shots/s with the charge)",
    ]


def find_mod(data: GameData, weapon: Slotted, name: str) -> Mod:
    """The mod of that name that fits `weapon` (names repeat across categories)."""
    fitting = []
    for m in (m for m in data.mods.mods if m.name == name):
        try:
            check(weapon, [] if m.exilus else [m], None, None, m if m.exilus else None)
        except BuildError:
            continue
        fitting.append(m)
    return only(fitting, "mod", name)


def find_arcane(data: GameData, weapon: Slotted, name: str) -> Arcane:
    fitting = []
    for a in (a for a in data.arcanes if a.name == name):
        try:
            check(weapon, [], None, a)
        except BuildError:
            continue
        fitting.append(a)
    return only(fitting, "arcane", name)


def only[T](found: list[T], kind: str, name: str) -> T:
    if len(found) != 1:
        raise BuildError(f"unknown_{kind}", f"{kind} {name!r}: {len(found)} matches", kind)
    return found[0]

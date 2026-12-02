"""A checked build, ready to shoot: build rules, effects in slot order, shot parts per form.

Shared by `evaluate` (arsenal and hit DPS), the conditions and the combat timeline.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.domain import families
from app.domain.conditions import KILL, FightState, applies
from app.domain.effects import DamageType, Trigger
from app.domain.elements import ELEMENTS
from app.domain.hit import AttackStats, Bonus
from app.domain.stats import value_for
from app.gamedata.models import (
    Arcane,
    Attack,
    Effects,
    Headshot,
    Incarnon,
    Mod,
    ModSet,
    Perk,
    Weapon,
)
from app.optimize.candidates import Slotted, arcane_fits, fits
from app.optimize.head import HEAD_TRIGGERS
from app.optimize.shot import Form, Shot, shot

MAX_SLOTS = 8
ZOOM = "Zoom bonus"


class BuildError(ValueError):
    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code, self.message, self.field = code, message, field


def check(
    weapon: Slotted,
    mods: Sequence[Mod],
    bonus: DamageType | None,
    arcane: Arcane | None = None,
    exilus: Mod | None = None,
) -> None:
    """Build rules: arcane class, slots, exilus slot (Q30), duplicates, category,
    compatibility tags (G56), families, bonus element."""
    if arcane and not arcane_fits(weapon, arcane):
        raise BuildError("incompatible_arcane", f"{arcane.name} does not fit", "arcane")
    if len(mods) > MAX_SLOTS:
        raise BuildError("too_many_mods", f"at most {MAX_SLOTS} mods", "mods")
    if exilus is not None and not exilus.exilus:
        raise BuildError("not_exilus", f"{exilus.name} does not fit the exilus slot", "exilus")
    equipped = [*mods, *([exilus] if exilus else [])]
    fields = [f"mods[{i}]" for i in range(len(mods))] + (["exilus"] if exilus else [])
    seen: set[str] = set()
    for m, field in zip(equipped, fields, strict=True):
        if m.unique_name in seen:
            raise BuildError("duplicate_mod", f"{m.name} equipped twice", field)
        seen.add(m.unique_name)
        if m.category != weapon.mod_category:
            raise BuildError("incompatible_mod", f"{m.name} is a {m.category} mod", field)
        if not fits(weapon, m):
            raise BuildError("incompatible_mod", f"{m.name} does not fit {weapon.name}", field)
    clash = families.clashes((m.unique_name, m.family) for m in equipped)
    if clash:
        names = {m.unique_name: m.name for m in equipped}
        a, b = clash[0]
        raise BuildError("family_clash", f"{names[a]} and {names[b]} clash", "mods")
    if bonus is not None:
        allowed = weapon.bonus_element.elements if weapon.bonus_element else []
        if bonus not in allowed:
            raise BuildError(
                "no_bonus_element", f"{weapon.name} has no {bonus} bonus", "bonus_element"
            )
        if bonus not in ELEMENTS:
            raise BuildError("not_supported", f"{bonus} bonus not modelled yet", "bonus_element")


def bonuses(
    value_class: str,
    entries: Sequence[Effects],
    *,
    aiming: bool = False,
    triggers: frozenset[Trigger] = frozenset(),
) -> list[Bonus]:
    """Effects in slot order, max rank (Q33). By default unconditional and hip-fire: what the
    arsenal shows. `triggers`: conditions counted as met, their effects at max stacks (R2);
    `value_class`: the `Effect.class_values` key (the gun's WFCD type)."""
    out: list[Bonus] = []
    state = FightState(aiming=aiming, full=triggers)
    for entry in entries:
        for e in entry.effects:
            if not applies(e, state):
                continue
            if e.when.trigger == Trigger.ALWAYS:
                out.append((e, value_for(e, value_class)))
            else:
                out.append((e, value_for(e, value_class, e.per.max_stacks)))
    return out


def chosen_perks(incarnon: Incarnon | None, names: Sequence[str]) -> list[Perk]:
    if names and incarnon is None:
        raise BuildError("no_perks", "not an Incarnon weapon", "perks")
    by_name = {p.name: p for p in incarnon.perks} if incarnon else {}
    out: list[Perk] = []
    for i, name in enumerate(names):
        perk = by_name.get(name)
        if perk is None:
            raise BuildError("unknown_perk", f"no perk {name!r}", f"perks[{i}]")
        if any(p.tier == perk.tier for p in out):
            raise BuildError("perk_tier_clash", f"two perks in EVO{perk.tier}", f"perks[{i}]")
        out.append(perk)
    return out


def form_parts(
    weapon: Weapon, incarnon: Incarnon | None, form: Form
) -> list[tuple[AttackStats, Attack | None]]:
    """(stats, attack) per part of one shot; normal form = its `shot_parts`, else the DE
    summary + first attack."""
    attacks = {a.name: a for a in weapon.attacks}
    if form == "normal":
        if weapon.shot_parts:
            return [(attack_stats(weapon, attacks[n]), attacks[n]) for n in weapon.shot_parts]
        first = weapon.attacks[0] if weapon.attacks else None
        return [(summary_stats(weapon), first)]  # main attack: step 8
    if incarnon is None:
        raise ValueError(f"{weapon.name} has no Incarnon Form")
    return [(attack_stats(weapon, a), a) for a in (attacks[n] for n in incarnon.attacks)]


def perk_effects(p: Perk, form: Form) -> Effects:
    """The perk's effects in `form`: lines for the other form dropped."""
    kept = [e for e in p.effects.effects if e.when.form in (None, form)]
    if len(kept) == len(p.effects.effects):
        return p.effects
    return p.effects.model_copy(update={"effects": kept})


def summary_stats(weapon: Weapon) -> AttackStats:
    """DE's summary stats: the whole normal-form shot, as the arsenal shows it."""
    return AttackStats(
        damage=weapon.damage,
        critical_chance=weapon.critical_chance,
        critical_multiplier=weapon.critical_multiplier,
        status_chance=weapon.status_chance,
        multishot=weapon.multishot,
    )


def attack_stats(weapon: Weapon, a: Attack) -> AttackStats:
    """One WFCD attack's own stats (Incarnon Form parts, the primer's blast)."""
    return AttackStats(
        damage=a.damage,
        critical_chance=a.critical_chance,
        critical_multiplier=a.critical_multiplier,
        status_chance=a.status_chance,
        multishot=a.multishot or weapon.multishot,
    )


def set_entries(mods: Sequence[Mod], sets: Mapping[str, ModSet]) -> list[tuple[str, Effects]]:
    """One entry per mod set on the gun: the bonus for the pieces equipped on it (DE set
    stats, index = pieces - 1; Vigilante +5% crit tier per piece, saved Critical_Hit:415)."""
    out = []
    for uid, n in sorted(Counter(m.mod_set for m in mods if m.mod_set).items()):
        s = sets.get(uid)
        if s is None:
            raise ValueError(f"mod set {uid} not given")
        name = uid.rsplit("/", 1)[-1].removesuffix("SetMod")
        out.append((f"{name} set ({n}/{s.num_upgrades})", s.bonuses[min(n, len(s.bonuses)) - 1]))
    return out


@dataclass(frozen=True)
class Loadout:
    """A checked build, ready to shoot: shared by `evaluate` and the combat timeline."""

    weapon: Weapon
    form: Form
    picked: list[Perk]
    active: list[Perk]
    named: list[tuple[str, Effects]]  # mods + active perks + arcane + set bonuses
    parts: list[tuple[AttackStats, Attack | None]]
    no_multishot: set[str]
    bonus_element: tuple[DamageType, float] | None
    mark: Headshot | None  # this form is aimed at heads
    sets: list[str]  # mod set entries in `named`
    note: str | None  # main_attack.json limit for this form
    kills_held: bool = True  # False: kill stacks at 0 (Start of a fight, G109)
    main: str | None = None  # Incarnon Form part that takes the form-only base lines

    @property
    def value_class(self) -> str:
        return self.weapon.weapon_type

    @property
    def kill_triggers(self) -> frozenset[Trigger]:
        return KILL if self.kills_held else frozenset()

    @property
    def fight_start(self) -> bool:
        return not self.kills_held

    @property
    def beam_ramp_start(self) -> float | None:
        return self.weapon.beam_ramp_start

    @property
    def sniper_combo_min(self) -> int | None:
        return self.weapon.sniper_combo_min

    def body_bonuses(self) -> list[Bonus]:
        return bonuses(self.value_class, [e for _, e in self.named])

    def aimed(self) -> list[tuple[str, Effects]]:
        """Entries counted on a form aimed at heads: + the sniper's highest zoom."""
        zoom = self.weapon.zoom
        return self.named + ([(ZOOM, zoom)] if zoom else [])

    def head_bonuses(self, triggered: bool) -> list[Bonus]:
        entries = [e for _, e in self.aimed()]
        triggers = HEAD_TRIGGERS if triggered else frozenset()
        return bonuses(self.value_class, entries, aiming=True, triggers=triggers)

    def shot(self, b: list[Bonus]) -> Shot:
        return shot(
            self.weapon, self.parts, self.no_multishot, b, self.bonus_element, self.form, self.main
        )


def _share(weapon: Weapon, bonus: DamageType | None, share: float | None) -> float | None:
    if not bonus or not weapon.bonus_element:
        return None
    top = weapon.bonus_element.max_share
    if share is None:
        return top
    if not 0 < share <= top:
        raise BuildError("bad_bonus_share", f"bonus share must be in (0, {top}]", "bonus_share")
    return share


def loadout(
    weapon: Weapon,
    mods: Sequence[Mod],
    bonus: DamageType | None = None,
    incarnon: Incarnon | None = None,
    perks: Sequence[str] = (),
    form: Form | None = None,
    arcane: Arcane | None = None,
    sets: Mapping[str, ModSet] | None = None,
    exilus: Mod | None = None,
    share: float | None = None,
) -> Loadout:
    """`form` defaults to Incarnon Form for Incarnon guns (Q11); `sets`: every mod set of
    `mods` by uniqueName; `exilus`: the mod in the exilus slot; `share`: the bonus element's
    share of the weapon's own roll (default: the max)."""
    check(weapon, mods, bonus, arcane, exilus)
    mods = [*mods, *([exilus] if exilus else [])]
    picked = chosen_perks(incarnon, perks)
    form = form or ("incarnon" if incarnon else "normal")
    active = [p for p in picked if p.form in ("both", form)]
    share = _share(weapon, bonus, share)
    set_named = set_entries(mods, sets or {})
    return Loadout(
        weapon=weapon,
        form=form,
        picked=picked,
        active=active,
        named=[(m.name, m.effects) for m in mods]
        + [(p.name, perk_effects(p, form)) for p in active]
        + ([(arcane.name, arcane.effects)] if arcane else [])
        + set_named,
        parts=form_parts(weapon, incarnon, form),
        no_multishot=set(incarnon.no_multishot) if incarnon and form == "incarnon" else set(),
        bonus_element=(bonus, share) if bonus is not None and share is not None else None,
        mark=next((h for h in weapon.headshot if h.form == form), None),
        sets=[n for n, _ in set_named],
        note=incarnon.note if incarnon and form == "incarnon" else None,
        main=incarnon.attacks[0] if incarnon and form == "incarnon" else None,
    )

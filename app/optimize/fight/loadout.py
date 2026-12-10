"""A checked build, ready to shoot: build rules, effects in slot order, shot parts per form.

Shared by `evaluate` (arsenal and hit DPS), the conditions and the combat timeline.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from app.domain import families
from app.domain.damage.damage_type import DamageType
from app.domain.damage.elements import ELEMENTS
from app.domain.damage.hit import Bonus
from app.domain.mods.conditions import FightState, KillTimes, applies
from app.domain.mods.effects import KILL, Trigger
from app.domain.mods.polarity import REGULAR_SLOTS
from app.domain.mods.stats import value_for
from app.domain.weapons.forms import BOTH, INCARNON, NORMAL, Form
from app.domain.weapons.kinds import FillKind
from app.gamedata.incarnon import Incarnon
from app.gamedata.models import (
    Arcane,
    Effects,
    Headshot,
    Mod,
    ModSet,
    Perk,
    Weapon,
)
from app.optimize.fight.candidates import Slotted, arcane_fits, fits
from app.optimize.fight.head import HEAD_TRIGGERS
from app.optimize.fight.shot import FiredForm, Part, Shot, attack_stats, shot, summary_stats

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
    if len(mods) > REGULAR_SLOTS:
        raise BuildError("too_many_mods", f"at most {REGULAR_SLOTS} mods", "mods")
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
                out.append(Bonus(e, value_for(e, value_class)))
            else:
                out.append(Bonus(e, value_for(e, value_class, e.per.max_stacks)))
    return out


def chosen_perks(incarnon: Incarnon | None, names: Sequence[str]) -> list[Perk]:
    if names and incarnon is None:
        raise BuildError("no_perks", "not an Incarnon weapon", "perks")
    return named_perks(incarnon.perks if incarnon else [], names)


def named_perks(perks: Sequence[Perk], names: Sequence[str]) -> list[Perk]:
    """The perks named, in order, at most one per EVO tier (gun or melee)."""
    by_name = {p.name: p for p in perks}
    out: list[Perk] = []
    for i, name in enumerate(names):
        perk = by_name.get(name)
        if perk is None:
            raise BuildError("unknown_perk", f"no perk {name!r}", f"perks[{i}]")
        if any(p.tier == perk.tier for p in out):
            raise BuildError("perk_tier_clash", f"two perks in EVO{perk.tier}", f"perks[{i}]")
        out.append(perk)
    return out


def fired_form(weapon: Weapon, incarnon: Incarnon | None, form: Form) -> FiredForm:
    """`form` of the gun. Parts: (stats, attack) per part of one shot; normal form = its
    `shot_parts`, else the DE summary + first attack."""
    attacks = {a.name: a for a in weapon.attacks}
    mark = next((h for h in weapon.headshot if h.form == form), None)
    if form == NORMAL:
        if weapon.shot_parts:
            parts = [Part(attack_stats(weapon, attacks[n]), attacks[n]) for n in weapon.shot_parts]
        else:
            first = weapon.attacks[0] if weapon.attacks else None
            parts = [Part(summary_stats(weapon), first)]  # main attack: step 8
        return FiredForm(NORMAL, parts, mark=mark)
    if incarnon is None:
        raise ValueError(f"{weapon.name} has no Incarnon Form")
    parts = [Part(attack_stats(weapon, a), a) for a in (attacks[n] for n in incarnon.attacks)]
    no_multishot = frozenset(incarnon.no_multishot)
    return FiredForm(
        INCARNON,
        parts,
        no_multishot,
        incarnon.attacks[0],
        mark,
        incarnon.note,
        incarnon.charges,
        incarnon.gauge,
    )


def perk_effects(p: Perk, form: Form) -> Effects:
    """The perk's effects in `form`: lines for the other form dropped."""
    kept = [e for e in p.effects.effects if e.when.form in (None, form)]
    if len(kept) == len(p.effects.effects):
        return p.effects
    return p.effects.model_copy(update={"effects": kept})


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
    fired: FiredForm
    picked: list[Perk]
    active: list[Perk]
    named: list[tuple[str, Effects]]  # mods + active perks + arcane + set bonuses
    bonus_element: tuple[DamageType, float] | None
    sets: list[str]  # mod set entries in `named`
    kills_held: bool = True  # False: kill stacks at 0 (Start of a fight, G109)
    kill_times: KillTimes | None = None  # set kill stacks; None: at max (G154)
    form_start: bool = False  # an Incarnon gauge cycle starts at the form, charges full (G165)

    @property
    def form(self) -> Form:
        return self.fired.name

    @property
    def parts(self) -> list[Part]:
        return self.fired.parts

    @property
    def mark(self) -> Headshot | None:
        return self.fired.mark

    def with_parts(self, parts: list[Part]) -> "Loadout":
        """The same build firing `parts` (the primer's blast, the crowd's area parts)."""
        return replace(self, fired=replace(self.fired, parts=parts))

    @property
    def value_class(self) -> str:
        return self.weapon.weapon_type

    @property
    def kill_triggers(self) -> frozenset[Trigger]:
        return KILL if self.kills_held else frozenset()

    @property
    def head_fill(self) -> bool:
        """A weak-point gauge: the normal-form shots that fill it hit heads (owner,
        2026-12-06; saved Strun_Incarnon_Genesis:14)."""
        gauge = self.fired.gauge
        return gauge is not None and gauge.kind == FillKind.WEAKPOINT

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
        return shot(self.weapon, self.fired, b, self.bonus_element)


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
    form = form or (INCARNON if incarnon else NORMAL)
    active = [p for p in picked if p.form in (BOTH, form)]
    share = _share(weapon, bonus, share)
    set_named = set_entries(mods, sets or {})
    return Loadout(
        weapon=weapon,
        fired=fired_form(weapon, incarnon, form),
        picked=picked,
        active=active,
        named=[(m.name, m.effects) for m in mods]
        + [(p.name, perk_effects(p, form)) for p in active]
        + ([(arcane.name, arcane.effects)] if arcane else [])
        + set_named,
        bonus_element=(bonus, share) if bonus is not None and share is not None else None,
        sets=[n for n, _ in set_named],
    )

"""Incarnon melee builds (PLAN G99): always in Incarnon Form (Q3, steady state; entering it is
not counted). The form's EVO1 stats (the common part, Q2) and one perk per EVO tier, best or
none (G83), count as named entries beside the mods. Perks for the normal form only never act.
"""

from collections.abc import Sequence

from app.domain.effects import Support
from app.gamedata.melee import MeleeWeapon
from app.gamedata.models import Effects, Perk
from app.optimize.loadout import BuildError
from app.optimize.search import Option

FORM = "Incarnon Form"  # entry name of the form's own stats


def perk_options(weapon: MeleeWeapon) -> list[list[Option]]:
    """One choice slot per EVO tier: none, or a fully modelled perk with effects (R6)."""
    ev = weapon.evolutions
    if ev is None:
        return []
    return [
        [None, *(p for p in ev.perks if p.tier == tier and _counted(p))]
        for tier in sorted({p.tier for p in ev.perks})
    ]


def chosen(weapon: MeleeWeapon, names: Sequence[str]) -> list[Perk]:
    """The named perks of `weapon`, at most one per EVO tier."""
    by_name = {p.name: p for p in weapon.evolutions.perks} if weapon.evolutions else {}
    out: list[Perk] = []
    for i, name in enumerate(names):
        perk = by_name.get(name)
        if perk is None:
            raise BuildError("unknown_perk", f"no perk {name!r}", f"perks[{i}]")
        if any(p.tier == perk.tier for p in out):
            raise BuildError("perk_tier_clash", f"two perks in EVO{perk.tier}", f"perks[{i}]")
        out.append(perk)
    return out


def form_entries(weapon: MeleeWeapon, perks: Sequence[Perk]) -> list[tuple[str, Effects]]:
    """The form's stats, then the perks that act in it; nothing for other weapons."""
    if weapon.evolutions is None:
        return []
    acting = [(p.name, p.effects) for p in perks if p.form != "normal"]
    return [(FORM, weapon.evolutions.form), *acting]


def _counted(p: Perk) -> bool:
    return p.form != "normal" and p.effects.support == Support.FULL and bool(p.effects.effects)

"""Incarnon perks joined to guns by name (melee and unknown names drop out), plus the
Incarnon Form shot parts from reference/main_attack.json (`hits`: a part landing more than
once per shot is listed that many times), the form's charges (its first part's, wiki weapon
modules) and the gauge fill count of the gun's Genesis or own page."""

import re
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from app.domain.mods.effects import Parsed, Trigger
from app.gamedata.incarnon import Gauge, Incarnon
from app.gamedata.models import Perk, Weapon
from app.parse.incarnon import parse_perk
from app.pipeline.build.effects import Overrides
from app.pipeline.build.gaps import Gaps
from app.pipeline.build.inputs import require_verified
from app.pipeline.errors import DataGap, RefreshError
from app.pipeline.sources.wiki.incarnon import FORM_TIER, RawPerk
from app.pipeline.sources.wiki.incarnon_gauge import RawGauge
from app.pipeline.sources.wiki.weapon_data import WeaponData

FILE = "main_attack.json"
# In a perk's icon name: its stacks are lost on reload (Stug GainMultishotOnFireResetOnReload,
# Strun MultishotIncreasesOnEachShotResetsOnReload; saved Incarnon_Evolutions:3429, :3525).
RESETS_ON_RELOAD = re.compile(r"Resets?OnReload")


def reset_on_reload(parsed: Parsed) -> Parsed:
    """The perk's stacking effects marked as lost on every reload."""
    effects = [
        e.model_copy(update={"when": e.when.model_copy(update={"resets_on_reload": True})})
        if e.when.trigger not in (Trigger.ALWAYS, Trigger.ON_RELOAD)
        else e
        for e in parsed.effects
    ]
    return Parsed(effects=effects, unparsed=parsed.unparsed)


def gun_blocks(raw: list[RawPerk], guns: list[Weapon]) -> set[str]:
    """The Genesis blocks (or native pages) that give perks to guns."""
    names = {w.name.casefold() for w in guns}
    return {r.block for r in raw if r.weapon.casefold() in names}


def check_owners(raw: list[RawPerk], names: set[str]) -> None:
    """Every perk row names a gun or melee weapon, kept or excluded: a renamed or misspelt
    weapon fails instead of losing its perks."""
    known = {n.casefold() for n in names}
    unknown = sorted({r.weapon for r in raw if r.weapon.casefold() not in known})
    if unknown:
        raise RefreshError(f"Incarnon perks of no gun or melee weapon: {', '.join(unknown)}")


def build(
    raw: list[RawPerk],
    guns: list[Weapon],
    overrides: Overrides,
    table: dict[str, Any],
    gaps: Gaps,
    gauges: Mapping[str, RawGauge],
    module: Mapping[str, WeaponData],
    excluded: frozenset[str] = frozenset(),
) -> list[Incarnon]:
    """A gun with perks but no main_attack row is a gap (new gun: excluded, U7); `module`:
    the saved wiki weapon modules by unique name (the form's `IncarnonCharges`)."""
    by_name = {w.name.casefold(): w for w in guns}
    perks: dict[str, list[Perk]] = defaultdict(list)
    blocks: dict[str, str] = {}
    for r in raw:
        gun = by_name.get(r.weapon.casefold())
        if gun is None:
            continue
        blocks[gun.unique_name] = r.block
        if r.tier == FORM_TIER:
            continue
        parsed, form = parse_perk(r.lines, r.notes)
        if RESETS_ON_RELOAD.search(r.icon):
            parsed = reset_on_reload(parsed)
        text = r.lines + r.notes
        effects = overrides.apply(f"{gun.unique_name}#{r.name}", parsed, text)
        perks[gun.unique_name].append(
            Perk(tier=r.tier, name=r.name, form=form, text=text, effects=effects)
        )
    rows: dict[str, dict[str, Any]] = table.get("weapons", {})
    for uid in sorted(perks.keys() - rows.keys()):
        gun = next(w for w in guns if w.unique_name == uid)
        gaps.exclude(uid, gun.name, DataGap(f"Incarnon perks but no row in reference/{FILE}"))
        del perks[uid]
    _check(rows, {w.unique_name: w for w in guns}, set(perks) | gaps.ids | excluded)
    by_id = {w.unique_name: w for w in guns}
    return [
        Incarnon(
            unique_name=u,
            name=by_id[u].name,
            attacks=[
                part
                for part in rows[u]["incarnon"]
                for _ in range(rows[u].get("hits", {}).get(part, 1))
            ],
            no_multishot=rows[u].get("no_multishot", []),
            note=rows[u].get("note"),
            perks=p,
            charges=_charges(module.get(u), rows[u]["incarnon"][0]),
            gauge=_gauge(gauges.get(blocks[u]), rows[u]),
        )
        for u, p in sorted(perks.items())
    ]


def _charges(data: WeaponData | None, part: str) -> int | None:
    attack = data.attacks.get(part) if data else None
    return attack.incarnon_charges if attack else None


def _gauge(raw: RawGauge | None, row: dict[str, Any]) -> Gauge | None:
    if raw is None:
        return None
    return Gauge(
        hits=raw.hits,
        kind=raw.kind,
        per_pellet=raw.per_pellet,
        source=raw.source,
        transmute_s=row.get("transmute_s"),
        transmute_source=row.get("transmute_source"),
    )


def _check(rows: dict[str, dict[str, Any]], guns: dict[str, Weapon], known: set[str]) -> None:
    """Rows of guns with perks are valid; rows of excluded guns (in `known`) are kept."""
    stray = sorted(rows.keys() - known)
    if stray:
        raise RefreshError(f"reference/{FILE}: rows without perks {stray}")
    for uid, row in rows.items():
        if uid not in guns:
            continue  # excluded gun: its row is checked once it is built
        require_verified(row, FILE, uid)
        parts, flat = row.get("incarnon"), row.get("no_multishot", [])
        hits = row.get("hits", {})  # part -> hits per shot (Vectis embed, PLAN G75)
        known = {a.name for a in guns[uid].attacks}
        if not (
            isinstance(parts, list)
            and parts
            and all(isinstance(p, str) for p in parts)
            and len(set(parts)) == len(parts)
            and set(parts) <= known
            and isinstance(flat, list)
            and all(isinstance(p, str) for p in flat)
            and set(flat) <= set(parts)
            and isinstance(hits, dict)
            and set(hits) <= set(parts)
            and all(
                isinstance(n, int) and not isinstance(n, bool) and n >= 2 for n in hits.values()
            )
            and isinstance(row.get("source"), str)
            and isinstance(row.get("note"), str | None)
            and _transmute_ok(row)
        ):
            raise RefreshError(f"reference/{FILE} {guns[uid].name}: invalid row {row}")


def _transmute_ok(row: dict[str, Any]) -> bool:
    """A measured transmute time comes with its source, or neither is set."""
    t, src = row.get("transmute_s"), row.get("transmute_source")
    if t is None:
        return src is None
    return isinstance(t, int | float) and not isinstance(t, bool) and t > 0 and isinstance(src, str)

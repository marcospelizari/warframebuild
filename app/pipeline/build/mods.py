"""Gun mods: DE ExportUpgrades filtered by uniqueName rules (G11/G31), plus their sets."""

import json
from collections import Counter, defaultdict
from typing import Any

from pydantic import ValidationError

from app.domain.mods.polarity import Polarity
from app.domain.weapons.kinds import ModCategory
from app.gamedata.models import Mod, ModSet
from app.pipeline.build.effects import Overrides, set_bonuses
from app.pipeline.build.families import derive as derive_families
from app.pipeline.build.inputs import records, require_verified
from app.pipeline.errors import RefreshError
from app.pipeline.sources.de_export import (
    MOD_CATEGORY,
    MOD_POLARITIES,
    OTHER_MOD_TYPES,
    UNTYPED_MOD,
    picture_name,
)
from app.pipeline.sources.de_text import clean_levels, clean_text
from app.pipeline.sources.export_plus import ExportPlus, known


def build(
    upgrades: Any,
    mod_filter: dict[str, Any],
    overrides: Overrides,
    families: dict[str, Any],
    exilus: dict[str, Any],
    plus: ExportPlus,
    textures: dict[str, str | None],
) -> tuple[list[Mod], list[ModSet], dict[str, int]]:
    rules = mod_filter["rules"]
    allow = {a["id"] for a in mod_filter.get("allow", [])}
    denied: Counter[str] = Counter()
    kept = []
    entries = records(upgrades, "ExportUpgrades")
    compat = _gun_compat(entries)
    for m in entries:
        category = _category(m, compat)
        if category is None:
            continue
        rule = None if m["uniqueName"] in allow else _deny_rule(m, rules)
        if rule:
            denied[rule] += 1
        elif not m.get("levelStats"):
            denied["no-level-stats"] += 1  # rivens (M2)
        else:
            kept.append(m | {"_category": category})

    starters = sorted(m["uniqueName"] for m in kept if m["uniqueName"] in plus.starter_mods)
    if starters:
        raise RefreshError(
            f"starter copies (export-plus isStarter) kept, add a reference/mod_filter.json rule: "
            f"{starters}"
        )

    names: defaultdict[str, list[str]] = defaultdict(list)
    for m in kept:
        names[m["name"]].append(m["uniqueName"])
    dups = {n: u for n, u in names.items() if len(u) > 1}
    if dups:
        raise RefreshError(
            "unclassified duplicate gun-mod names, add to "
            f"reference/mod_filter.json: {json.dumps(dups, indent=1)}"
        )

    try:
        family = derive_families(kept, families)
        for entry in exilus.get("mods", []):
            require_verified(entry, "exilus.json", entry["id"])
        extra_exilus = {e["id"] for e in exilus.get("mods", [])}
        unknown = sorted(extra_exilus - {m["uniqueName"] for m in kept})
        if unknown:
            raise RefreshError(f"reference/exilus.json: unknown gun mods {unknown}")
        mods = sorted(
            (
                _mod(
                    m,
                    overrides,
                    family.get(m["uniqueName"]),
                    m["uniqueName"] in extra_exilus,
                    plus,
                    textures.get(m["uniqueName"]),
                )
                for m in kept
            ),
            key=lambda m: m.unique_name,
        )
    except ValidationError as error:
        raise RefreshError(f"invalid mod values: {error}") from error
    used_sets = {m.mod_set for m in mods if m.mod_set}
    sets_raw = {s["uniqueName"]: s for s in upgrades.get("ExportModSet", [])}
    missing = sorted(used_sets - sets_raw.keys())
    if missing:
        raise RefreshError(f"mod sets missing in ExportModSet: {missing}")
    sets = []
    for uid in sorted(used_sets):
        stats = [clean_text(s) for s in sets_raw[uid].get("stats", [])]
        sets.append(
            ModSet(
                unique_name=uid,
                num_upgrades=sets_raw[uid]["numUpgradesInSet"],
                stats=stats,
                bonuses=set_bonuses(stats),
            )
        )
    return mods, sets, dict(sorted(denied.items()))


def _mod(
    m: dict[str, Any],
    overrides: Overrides,
    family: str | None,
    exilus: bool,
    plus: ExportPlus,
    texture: str | None,
) -> Mod:
    tags = plus.mod_tags.get(m["uniqueName"])
    description = clean_text("\n".join(m.get("description") or []))
    levels = clean_levels(m["levelStats"])
    return Mod(
        unique_name=m["uniqueName"],
        name=m["name"],
        category=m["_category"],
        compat_name=m.get("compatName") or "",
        polarity=_polarity(m),
        rarity=m["rarity"],
        base_drain=m["baseDrain"],
        fusion_limit=m["fusionLimit"],
        is_utility=bool(m.get("isUtility", False)),
        exilus=exilus or bool(m.get("isUtility", False)),
        mod_set=m.get("modSet"),
        family=family,
        description=description,
        level_stats=levels,
        effects=overrides.effects(
            m["uniqueName"], levels[-1], description, m["_category"] == ModCategory.MELEE
        ),
        compatibility_tags=known(tags.compatibility, m["name"]) if tags else None,
        incompatibility_tags=known(tags.incompatibility, m["name"]) if tags else None,
        compat_class=plus.mod_compat.get(m["uniqueName"]),
        texture_location=texture,
        picture=picture_name(m["uniqueName"], texture),
    )


def _gun_compat(entries: list[dict[str, Any]]) -> dict[str, ModCategory]:
    """Compat names used by typed gun mods of exactly one category (Sniper -> primary)."""
    seen: defaultdict[str, set[ModCategory]] = defaultdict(set)
    for m in entries:
        if m.get("type") in MOD_CATEGORY and m.get("compatName"):
            seen[m["compatName"]].add(MOD_CATEGORY[m["type"]])
    return {name: next(iter(cats)) for name, cats in seen.items() if len(cats) == 1}


def _category(m: dict[str, Any], compat: dict[str, ModCategory]) -> ModCategory | None:
    """DE `type`, or for an untyped mod (`---`: Sniper Ammo Mutation) its gun compat name."""
    if m.get("type") in MOD_CATEGORY:
        return MOD_CATEGORY[m["type"]]
    if m.get("type") in OTHER_MOD_TYPES:
        return None  # stances and the rest: not a weapon mod we build with
    if m.get("type") != UNTYPED_MOD:
        raise RefreshError(f"{m.get('name')}: unknown DE mod type {m.get('type')!r}")
    return compat.get(m.get("compatName") or "")


def _deny_rule(m: dict[str, Any], rules: list[dict[str, Any]]) -> str | None:
    for rule in rules:
        if rule["path_contains"] in m["uniqueName"]:
            prefixes = tuple(rule.get("unless_name_starts", ()))
            if prefixes and m["name"].startswith(prefixes):
                continue
            return str(rule["id"])
    return None


def _polarity(m: dict[str, Any]) -> Polarity:
    code = m.get("polarity")
    if code not in MOD_POLARITIES:
        raise RefreshError(f"{m['name']}: unknown DE polarity {code!r} (add it to MOD_POLARITIES)")
    return MOD_POLARITIES[code]

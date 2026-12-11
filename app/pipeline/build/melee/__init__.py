"""DE melee weapons + the wiki melee module -> melee weapons (PLAN G96)."""

from typing import Any

from pydantic import ValidationError

from app.domain.weapons import compatibility
from app.domain.weapons.kinds import ModCategory
from app.gamedata.melee.rules import HeavySlamRules
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.meta import Exclusion
from app.gamedata.models import BonusElement, Mod
from app.pipeline.build.starter import STARTER, starter
from app.pipeline.build.weapons import slugs
from app.pipeline.errors import RefreshError
from app.pipeline.sources.de_export import (
    DAMAGE_SLOT_COUNT,
    DAMAGE_SLOTS,
    DEFAULT_MAX_RANK,
    MELEE_CATEGORY,
    is_companion,
)
from app.pipeline.sources.export_plus import known
from app.pipeline.sources.wiki.melee import MeleeRow
from app.pipeline.sources.wiki.progenitor import Progenitor

NO_ROW = "not in the saved wiki melee module (class and polarities unknown)"
NO_TAGS = "not in the saved export-plus (mod classes and tags unknown): re-save it"
MIN_JOINED = 0.9  # fewer DE melee with a module row: the module is broken, not the weapons
SLAM = "slam"  # a weapon whose texts say this is slam-oriented (G96)
SLAM_TOLERANCE = 0.01  # DE heavy slam damage vs the rule's multiple of weapon damage


def build(
    records: list[dict[str, Any]],
    rows: dict[str, MeleeRow],
    classes: dict[str, Any],
    tags: dict[str, list[str]],
    parents: dict[str, str],
    textures: dict[str, str | None],
    progenitors: dict[str, Progenitor],
    evolutions: dict[str, list[str]],
    taken: set[str],
    slam: HeavySlamRules,
) -> tuple[list[MeleeWeapon], list[Exclusion]]:
    """`classes`: reference/weapon_classes.json (its melee category row; root rows where a
    class has its own mods; a root without a row adds nothing). `evolutions`: casefolded names
    with Genesis evolutions -> their perk lines (wiki_incarnon: "Mk1-Bo" is DE's "MK1-Bo").
    `taken`: gun slugs, which melee slugs must not repeat (one page per URL). `slam`: heavy
    slam damage must be its multiple of weapon damage (Melee:686)."""
    melee = [d for d in records if d.get("productCategory") == MELEE_CATEGORY]
    joined = [d for d in melee if d["uniqueName"] in rows]
    if melee and len(joined) < MIN_JOINED * len(melee):
        raise RefreshError(
            f"only {len(joined)} of {len(melee)} DE melee weapons are in the wiki melee module: "
            "re-save Module:Weapons/data/melee"
        )
    excluded = [
        Exclusion(unique_name=d["uniqueName"], name=d["name"], reason=NO_ROW)
        for d in melee
        if d["uniqueName"] not in rows
    ]
    excluded += [
        Exclusion(unique_name=d["uniqueName"], name=d["name"], reason=NO_TAGS)
        for d in joined
        if d["uniqueName"] not in tags
    ]
    joined = [d for d in joined if d["uniqueName"] in tags]
    excluded += [
        Exclusion(unique_name=d["uniqueName"], name=d["name"], reason=STARTER)
        for d in joined
        if starter(d["name"])
    ]
    joined = [d for d in joined if not starter(d["name"])]
    named = slugs([(d["uniqueName"], d["name"]) for d in joined])
    clash = sorted(set(named.values()) & taken)
    if clash:
        raise RefreshError(f"melee slugs repeat gun slugs: {clash}")
    slammers = _slam_oriented(joined, rows, evolutions)
    out = []
    for d in joined:
        row = rows[d["uniqueName"]]
        _check_slam(d, slam)
        out.append(
            _weapon(
                d,
                row,
                named[d["uniqueName"]],
                tags,
                _mod_classes(_chain(d["uniqueName"], parents), classes),
                textures.get(d["uniqueName"]),
                _bonus(progenitors.get(d["name"])),
                row.native_incarnon or d["name"].casefold() in evolutions,
                d["uniqueName"] in slammers,
            )
        )
    return sorted(out, key=lambda w: w.unique_name), excluded


def _weapon(
    d: dict[str, Any],
    row: MeleeRow,
    slug: str,
    tags: dict[str, list[str]],
    chain: list[str],
    texture: str | None,
    bonus: BonusElement | None,
    incarnon: bool,
    slam: bool,
) -> MeleeWeapon:
    per_hit = d["damagePerShot"]
    if len(per_hit) != DAMAGE_SLOT_COUNT or any(per_hit[len(DAMAGE_SLOTS) :]):
        raise RefreshError(f"{d['name']}: damagePerShot format changed")
    uid = d["uniqueName"]
    try:
        return MeleeWeapon(
            unique_name=uid,
            name=d["name"],
            slug=slug,
            weapon_class=row.weapon_class,
            damage={t: float(v) for t, v in zip(DAMAGE_SLOTS, per_hit, strict=False) if v},
            critical_chance=d["criticalChance"],
            critical_multiplier=d["criticalMultiplier"],
            status_chance=d["procChance"],
            attack_speed=d["fireRate"],
            range=d["range"],
            follow_through=d["followThrough"],
            combo_duration=d["comboDuration"],
            heavy_slam_attack=d["heavySlamAttack"],
            heavy_slam_radial_damage=d["heavySlamRadialDamage"],
            heavy_slam_radius=d["heavySlamRadius"],
            slam=slam,
            polarities=row.polarities,
            exilus_polarity=row.exilus_polarity,
            stance_polarity=row.stance_polarity,
            max_rank=d.get("maxLevelCap", DEFAULT_MAX_RANK),
            mastery_req=d["masteryReq"],
            riven_disposition=d["omegaAttenuation"],
            mod_classes=chain,
            compatibility_tags=known(tags[uid], d["name"]),
            bonus_element=bonus,
            incarnon=incarnon,
            evolutions=None,  # melee_incarnon.apply
            throw=row.throw,
            texture_location=texture,
        )
    except (ValidationError, KeyError) as error:
        raise RefreshError(f"{d['name']}: invalid melee values: {error}") from error


def _slam_oriented(
    joined: list[dict[str, Any]], rows: dict[str, MeleeRow], evolutions: dict[str, list[str]]
) -> set[str]:
    """uniqueNames of slam-oriented weapons (G96): the DE description or an Incarnon evolution
    mentions slam, or a weapon of the same module `Family` does (data rule only, no hand list)."""
    own = {
        d["uniqueName"]
        for d in joined
        if SLAM in d.get("description", "").casefold()
        or any(SLAM in line.casefold() for line in evolutions.get(d["name"].casefold(), []))
    }
    families = {rows[u].family for u in own if rows[u].family}
    return own | {d["uniqueName"] for d in joined if rows[d["uniqueName"]].family in families}


def _check_slam(d: dict[str, Any], slam: HeavySlamRules) -> None:
    expected = slam.damage_multiplier * sum(d["damagePerShot"])
    found = d.get("heavySlamRadialDamage")
    if not isinstance(found, int | float) or abs(found - expected) > SLAM_TOLERANCE * expected:
        raise RefreshError(
            f"{d['name']}: heavy slam damage {found} is not {slam.damage_multiplier}x weapon "
            "damage (Melee:686): check reference/melee_rules.json"
        )


def _chain(unique_name: str, parents: dict[str, str]) -> list[str]:
    chain = [unique_name]
    while (parent := parents.get(chain[-1])) is not None and parent not in chain:
        chain.append(parent)
    return chain


def _mod_classes(chain: list[str], classes: dict[str, Any]) -> list[str]:
    category = classes.get("category", {}).get("melee")
    if category is None:
        raise RefreshError("reference/weapon_classes.json: no `category.melee` row (G96)")
    root = classes.get("roots", {}).get(chain[-1], {})
    every = classes.get("all", {}).get("classes", [])
    return sorted({*chain, *category["classes"], *root.get("classes", []), *every})


def check_mods_fit(mods: list[Mod], weapons: list[MeleeWeapon]) -> None:
    """Every melee mod for player weapons fits some melee weapon: a new class whose own mods
    fit nothing needs a root row in reference/weapon_classes.json (G96). Companion mods
    (compat under /Pets/) are step 13; mods not in the saved export-plus yet (tags None)
    are listed by `check.untagged_lines` (G56)."""
    lost = sorted(
        m.name
        for m in mods
        if m.category == ModCategory.MELEE
        and m.compatibility_tags is not None
        and not is_companion(m.compat_class)
        and not any(
            compatibility.fits(
                w.mod_classes,
                w.compatibility_tags,
                m.compat_class,
                m.compatibility_tags,
                m.incompatibility_tags,
            )
            for w in weapons
        )
    )
    if lost:
        raise RefreshError(
            f"melee mods that fit no melee weapon (add a root row to "
            f"reference/weapon_classes.json): {lost}"
        )


def _bonus(p: Progenitor | None) -> BonusElement | None:
    return (
        BonusElement(elements=list(p.elements), max_share=p.max_share, page=p.page) if p else None
    )

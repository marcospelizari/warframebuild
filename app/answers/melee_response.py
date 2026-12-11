"""A melee weapon's stored builds -> the melee /builds response (PLAN G98): each build is
re-scored by the melee code for its kill times and crowd; no search."""

import math
from pathlib import Path

from app.answers.assumptions import incarnon_melee, not_counted
from app.answers.build_response import combat_ref, slot_ref
from app.answers.mod_items import arcane_item, mod_item
from app.answers.schemas.build import ArcaneRef, BonusElement
from app.answers.schemas.melee import (
    Crowd,
    MeleeArsenal,
    MeleeBuild,
    MeleeBuildsResponse,
    MeleeModeBuilds,
    MeleePerk,
    MeleeRef,
)
from app.domain.damage.damage_type import DamageType
from app.domain.damage.elements import PARTS
from app.domain.enemies.combat import kill_time
from app.domain.mods.effects import Stat
from app.domain.mods.polarity import REGULAR_SLOTS
from app.domain.mods.stats import modded
from app.gamedata.melee.builds import MeleeBuild as Stored
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Mod, Perk
from app.gamedata.release import Release
from app.gamedata.store import GameData
from app.optimize.melee.builds import build_loadout, melee_score, modes
from app.optimize.melee.combat import MeleeCombat
from app.optimize.melee.incarnon import chosen, form_entries
from app.optimize.melee.loadout import melee_loadout
from app.optimize.melee.slam import SlamCombat
from app.optimize.melee.throw import ThrowCombat, glaive
from app.optimize.scoring.single_target import same_picks, single_target


def melee_ref(weapon: MeleeWeapon) -> MeleeRef:
    return MeleeRef(slug=weapon.slug, name=weapon.name, weapon_type=weapon.weapon_class)


def expand(data: GameData, release: Release, slug: str, img_dir: Path) -> bytes:
    """`slug` must be a known melee slug; StaleRelease when the melee builds are stale."""
    stored = release.melee_builds(slug)
    weapon = data.melee_by_slug[slug]
    builds = stored.builds
    mod_ids = {m for b in builds for m in [*b.mods, *([b.exilus] if b.exilus else [])]}
    arcane_ids = {b.arcane for b in builds if b.arcane}
    out = MeleeBuildsResponse(
        release=release.id,
        dataset_hash=release.dataset_hash,
        weapon=melee_ref(weapon),
        incarnon=weapon.incarnon,
        polarities_unknown=stored.polarities_unknown,
        modes=[_mode(data, weapon, [b for b in builds if b.mode == m]) for m in modes(weapon)],
        mods=[mod_item(data.mod_by_id[m], img_dir) for m in sorted(mod_ids)],
        arcanes=[arcane_item(data.arcane_by_id[a], img_dir) for a in sorted(arcane_ids)],
    )
    return out.model_dump_json().encode()


def _mode(data: GameData, weapon: MeleeWeapon, builds: list[Stored]) -> MeleeModeBuilds:
    """`builds`: one mode's, Recommended first, then the factions and Single-target."""
    rec = builds[0]
    single = next((b for b in builds if b.single_target), None)
    return MeleeModeBuilds(
        mode=rec.mode,
        recommended=_build(data, weapon, rec),
        factions={b.faction: _build(data, weapon, b) for b in builds[1:] if b.faction},
        single_target=_build(single_target(data), weapon, single) if single else None,
        single_target_same=single is not None
        and same_picks(single, rec)
        and sorted(single.perks) == sorted(rec.perks),
    )


def _build(data: GameData, weapon: MeleeWeapon, b: Stored) -> MeleeBuild:
    mods = [data.mod_by_id[m] for m in b.mods]
    exilus = data.mod_by_id[b.exilus] if b.exilus else None
    arcane = data.arcane_by_id[b.arcane] if b.arcane else None
    perks = sorted(chosen(weapon, b.perks), key=lambda p: p.tier)
    lo = build_loadout(data, weapon, b.mode, mods, exilus, [arcane, *perks], b.element)
    enemies = [e for e in data.enemies if b.faction is None or e.faction == b.faction]
    scored = melee_score(data, lo, enemies)
    if isinstance(scored, MeleeCombat):
        crowd = Crowd(
            enemies=scored.enemies,
            share=scored.share,
            reach=scored.reach,
            radius=None,
            reached=scored.reached,
        )
    else:
        assert isinstance(scored, SlamCombat | ThrowCombat)
        radius = (
            glaive(weapon).radius if isinstance(scored, ThrowCombat) else weapon.heavy_slam_radius
        )
        crowd = Crowd(
            enemies=scored.enemies, share=scored.enemies, reach=None, radius=radius, reached=0.0
        )
    bonus = lo.bonus_element
    padded = [*mods, *[None] * (REGULAR_SLOTS - len(mods))]
    return MeleeBuild(
        mode=b.mode,
        faction=b.faction,
        status=b.status,
        evaluations=b.evaluations,
        score=b.score,
        kill_time=kill_time(b.score),
        forma=b.forma,
        slots=[slot_ref(i, m) for i, m in enumerate(padded)],
        exilus=slot_ref(REGULAR_SLOTS, exilus) if exilus else None,
        arcane=ArcaneRef(unique_name=arcane.unique_name, name=arcane.name) if arcane else None,
        perks=[MeleePerk(tier=p.tier, name=p.name) for p in perks],
        bonus_element=BonusElement(damage_type=bonus[0], share=bonus[1]) if bonus else None,
        combo=lo.combo,
        crowd=crowd,
        arsenal=arsenal(data, weapon, b.element, mods, exilus, perks),
        combat=combat_ref(scored.single, aimed=False),
        assumptions=[*incarnon_melee(weapon, perks), *not_counted(lo.named)],
    )


def arsenal(
    data: GameData,
    weapon: MeleeWeapon,
    element: DamageType | None,
    mods: list[Mod],
    exilus: Mod | None,
    perks: list[Perk],
) -> MeleeArsenal:
    """The normal attack with unconditional bonuses at combo 1x, no arcane (its effects are
    triggered), in form when the weapon has one."""
    form = form_entries(weapon, perks)
    lo = melee_loadout(
        weapon, mods, element, None, data.set_by_id, exilus, combo=1.0, incarnon=form
    )
    bonus = lo.body_bonuses()
    shot = lo.shot(bonus)
    hit = shot.hits[0]
    return MeleeArsenal(
        form=bool(form),
        damage=hit.arsenal_damage,
        combined={t: list(PARTS[t]) for t in hit.arsenal_damage if t in PARTS},
        total_damage=math.fsum(hit.arsenal_damage.values()),
        critical_chance=hit.critical_chance,
        critical_multiplier=hit.critical_multiplier,
        status_chance=hit.status_chance,
        attack_speed=weapon.attack_speed * shot.rate_factor,
        range=modded(weapon.range, Stat.RANGE, bonus),
    )

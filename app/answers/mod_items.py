"""Mod and arcane cards as the API sends them (editor picker, melee builds)."""

from pathlib import Path

from app.answers.schemas.lists import ArcaneItem, ModItem
from app.gamedata.images import PictureKind, picture_name, picture_path
from app.gamedata.models import Arcane, Mod


def image(img_dir: Path, kind: PictureKind, item: Mod | Arcane) -> str | None:
    name = picture_name(item.unique_name, item.texture_location)
    if name is None or not picture_path(img_dir, kind, name).is_file():
        return None
    return f"/img/{kind}/{name}"


def mod_item(m: Mod, img_dir: Path, compatible: bool = True, reason: str | None = None) -> ModItem:
    return ModItem(
        unique_name=m.unique_name,
        name=m.name,
        polarity=m.polarity or "",  # data mods always have one; rivens are advice
        rarity=m.rarity,
        rank=m.fusion_limit,
        drain=m.base_drain + m.fusion_limit,
        exilus=m.exilus,
        family=m.family,
        mod_set=m.mod_set,
        support=m.effects.support,
        stats=m.level_stats[-1] if m.level_stats else [],
        description=m.description,
        image=image(img_dir, "mods", m),
        compatible=compatible,
        reason=reason,
    )


def arcane_item(
    a: Arcane, img_dir: Path, compatible: bool = True, reason: str | None = None
) -> ArcaneItem:
    return ArcaneItem(
        unique_name=a.unique_name,
        name=a.name,
        rarity=a.rarity,
        support=a.effects.support,
        stats=a.level_stats[-1] if a.level_stats else [],
        image=image(img_dir, "arcanes", a),
        compatible=compatible,
        reason=reason,
    )

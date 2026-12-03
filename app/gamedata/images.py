"""Where cached pictures live (written by refresh, served by /img): gun icons by slug, mod
and arcane pictures by the name refresh stored (`Mod.picture`, `Arcane.picture`)."""

from pathlib import Path
from typing import Literal

PictureKind = Literal["mods", "arcanes"]


def image_path(img_dir: Path, slug: str) -> Path:
    return img_dir / "weapons" / f"{slug}.png"


def picture_path(img_dir: Path, kind: PictureKind, name: str) -> Path:
    return img_dir / kind / name

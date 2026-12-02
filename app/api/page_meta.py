"""What a page's meta tags say (PLAN G88): shared by gun and melee pages."""

from dataclasses import dataclass

SITE = "warframeBuild"
SINGLE_TARGET = "single-target"  # /w/<slug>/single-target (G100); no faction has this name
FRAME = "frame"  # /w/<slug>/frame (G118)
PRIMER = "primer"  # /w/<slug>/primer (G49); no faction has this name


@dataclass(frozen=True)
class Meta:
    title: str
    description: str
    path: str  # canonical path
    image: str | None = None
    noindex: bool = False


def faction_slug(name: str) -> str:
    return name.lower().replace(" ", "-")

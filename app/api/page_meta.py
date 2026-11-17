"""What a page's meta tags say (PLAN G88): shared by gun and melee pages."""

from dataclasses import dataclass

SITE = "warframeBuild"


@dataclass(frozen=True)
class Meta:
    title: str
    description: str
    path: str  # canonical path
    image: str | None = None
    noindex: bool = False


def faction_slug(name: str) -> str:
    return name.lower().replace(" ", "-")

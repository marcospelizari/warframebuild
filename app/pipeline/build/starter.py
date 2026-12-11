"""Starter weapons left out (owner, 2026-12-11, G171): DE's MK1 weapons are weaker copies of
weapons with builds, for new players."""

STARTER = "starter weapon (MK1): not built"


def starter(name: str) -> bool:
    return name.casefold().startswith("mk1-")

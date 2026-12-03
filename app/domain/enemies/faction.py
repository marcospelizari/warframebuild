"""Factions as mod text names them."""

from enum import StrEnum


class Faction(StrEnum):
    """Faction names as mod text writes them (Bane/Expel/Cleanse "Damage to X").

    Mapping to the enemy factions (factions.json, R4) is step 8's job; a name not
    listed here leaves the line unparsed, so a new faction never passes as full.
    """

    CORPUS = "corpus"
    GRINEER = "grineer"
    INFESTED = "infested"
    OROKIN = "orokin"  # Corrupted
    MURMUR = "murmur"

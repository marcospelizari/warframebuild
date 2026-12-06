"""Mod and arcane rarity, as DE spells it; the card frame follows it."""

from enum import StrEnum


class Rarity(StrEnum):
    COMMON = "COMMON"
    UNCOMMON = "UNCOMMON"
    RARE = "RARE"
    LEGENDARY = "LEGENDARY"
    RIVEN = "RIVEN"  # a riven built by the advisor; DE gives none

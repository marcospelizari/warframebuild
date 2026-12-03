"""Damage types (saved Damage): the physical three, the elements, Void and Tau."""

from enum import StrEnum


class DamageType(StrEnum):
    """Damage types. Source encodings (DE slots, tags) live in the data adapters."""

    IMPACT = "impact"
    PUNCTURE = "puncture"
    SLASH = "slash"
    HEAT = "heat"
    COLD = "cold"
    ELECTRICITY = "electricity"
    TOXIN = "toxin"
    BLAST = "blast"
    RADIATION = "radiation"
    GAS = "gas"
    MAGNETIC = "magnetic"
    VIRAL = "viral"
    CORROSIVE = "corrosive"
    VOID = "void"
    TAU = "tau"


PHYSICAL_TYPES = frozenset({DamageType.IMPACT, DamageType.PUNCTURE, DamageType.SLASH})

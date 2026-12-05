"""Incarnon guns (gamedata/incarnon.json): the one owner of a gun's Incarnon facts. Refresh
writes them from the saved wiki pages and reference/main_attack.json; the calculator, the
answers and the refresh checks read them only from here.

A new Incarnon gun needs its saved Genesis (or own) page, its main_attack.json row, and a
refresh; the refresh lists one with no charge count or no gauge fill count.
"""

import math
from typing import Annotated

from pydantic import Field

from app.domain.weapons.kinds import FillKind
from app.gamedata.models import Model, Perk


class Gauge(Model):
    """The Incarnon Transmutation gauge: `hits` fill it (saved <gun>_Incarnon_Genesis)."""

    hits: Annotated[int, Field(ge=1)]
    kind: FillKind
    per_pellet: bool  # each Multishot pellet is a hit (Strun_Incarnon_Genesis:18)
    source: str  # saved page:line of the fill count (and of the no-Multishot line)
    # Measured switch into the form, s; None: the normal form's modded reload
    # (Strun_Incarnon_Genesis:19, Reload:1). From reference/main_attack.json.
    transmute_s: Annotated[float, Field(gt=0)] | None = None
    transmute_source: str | None = None

    def shots(self, multishot: float) -> int:
        """Normal-form shots that fill the gauge, every hit landing as `kind` (a pellet each
        when `per_pellet`)."""
        per_shot = multishot if self.per_pellet else 1.0
        return max(1, math.ceil(self.hits / per_shot - 1e-9))


class Incarnon(Model):
    """One gun's Incarnon Form and evolution perks (saved Incarnon_Evolutions / native pages)."""

    unique_name: str
    name: str
    attacks: list[str]  # Incarnon Form shot parts (reference/main_attack.json)
    no_multishot: list[str] = Field(default_factory=list)  # parts Multishot bonuses skip
    note: str | None = None  # modelling limit shown in /calc assumptions
    perks: list[Perk]
    # The form's own ammunition (saved Incarnon:184); None: not saved,
    # the form keeps the normal magazine and reload.
    charges: Annotated[int, Field(ge=1)] | None = None
    gauge: Gauge | None = None  # None: no fill count saved, the fight starts in form

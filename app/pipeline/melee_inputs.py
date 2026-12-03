"""Per-melee input keys for an incremental build-all (G90 U3, G96), like `gun_inputs`.

A melee weapon's key hashes everything its search reads: the weapon, every mod and arcane
that fits it (with the sets of those mods), the enemies, faction modifiers, status rules and
melee rules, plus the melee calculator version and the budget.
"""

from app.gamedata.store import GameData
from app.optimize.fight.candidates import arcane_fits, fits
from app.pipeline.gun_inputs import digest, dumped

INPUTS = "melee_inputs.json"
SHARED = ("enemies", "factions", "status_rules", "melee_rules")
PER_MELEE = frozenset({"melee", "mods", "arcanes"})
HASHED = PER_MELEE | set(SHARED)
NOT_READ = frozenset(
    {
        "meta",
        "joins",
        "weapons",
        "incarnon",  # gun Incarnon data (melee evolutions are in melee.json)
        "frame",  # gun Incarnon view switch (G118)
        "single_target",  # view switch, off on loaded data (G100)
        "archon_shards",
        "auras",
        "reference_head",
        "rivens",
    }
)


def melee_keys(data: GameData, calculator: str, budget: int) -> dict[str, str]:
    shared = digest([calculator, budget, *(dumped(getattr(data, f)) for f in SHARED)])
    sets = {s.unique_name: s for s in data.mods.sets}
    keys = {}
    for weapon in data.melee:
        mods = sorted((m for m in data.mods.mods if fits(weapon, m)), key=lambda m: m.unique_name)
        used_sets = sorted({m.mod_set for m in mods if m.mod_set})
        arcanes = sorted(
            (a for a in data.arcanes if arcane_fits(weapon, a)), key=lambda a: a.unique_name
        )
        keys[weapon.slug] = digest(
            [
                shared,
                dumped(weapon),
                dumped(mods),
                dumped([sets[s] for s in used_sets if s in sets]),
                dumped(arcanes),
            ]
        )
    return keys

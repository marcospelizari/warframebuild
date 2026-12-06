"""Riven advice for the Recommended build (PLAN G15, G95): which traits to look for.

The riven takes the Recommended build's weakest slot: an empty one, or the slot of the mod
whose removal costs least. A trait is scored as a riven holding it there, at the average
roll and rank 8 of a riven with two positives and one negative, so every trait gets a place
in the order. Capacity is not checked: the advice ranks traits, it does not build around a
riven. Positives rank by the score they reach; negatives by how little they cost next to the
best positive (utility traits such as Zoom cost nothing).
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from app.domain.damage.damage_type import DamageType
from app.domain.mods.effects import Support
from app.domain.mods.polarity import REGULAR_SLOTS
from app.domain.mods.rarity import Rarity
from app.domain.mods.rivens import at_value, trait_value
from app.domain.weapons import compatibility
from app.gamedata.builds import RivenAdvice, RivenRoll, RivenScore
from app.gamedata.models import Effects, Mod, Weapon
from app.gamedata.rivens import RivenTrait, RivenType
from app.gamedata.store import GameData
from app.optimize.layout import orders
from app.optimize.scoring.driver import enemies_for
from app.optimize.scoring.objectives import RankedObjective, combat_ranked, kill_schedule
from app.optimize.scoring.searches import build_loadout
from app.optimize.search import Result, rounded

PREFIX = "riven:"  # uniqueName of a riven scored as a mod


@dataclass(frozen=True)
class Roll:
    trait: RivenTrait
    value: float  # signed: a negative trait is below 0


@dataclass(frozen=True)
class Scored:
    roll: Roll  # the trait ranked
    score: float  # the Recommended build with the riven in its weakest slot
    tie: float  # its tie-break (G32): kill times move in whole shots


@dataclass(frozen=True)
class Advice:
    riven_type: str
    replaces: Mod | None  # the mod whose slot the riven takes; None: an empty slot
    slot_free: float  # the Recommended build with that slot empty
    positives: list[Scored]  # traits that add to the score, best first
    negatives: list[Scored]  # beside the best positive, least harmful first


def riven_type(data: GameData, weapon: Weapon) -> RivenType | None:
    """The riven type the gun takes, by the veiled riven's mod compatibility."""
    found = [
        t
        for t in data.rivens.types
        if compatibility.fits(
            weapon.mod_classes,
            weapon.compatibility_tags,
            t.compat_class,
            t.compatibility_tags,
            t.incompatibility_tags,
        )
    ]
    if len(found) > 1:
        raise ValueError(f"{weapon.name} fits several riven types: {[t.name for t in found]}")
    return found[0] if found else None


def advise(
    data: GameData, weapon: Weapon, recommended: Result, bonus: DamageType | None = None
) -> Advice | None:
    """None: the gun takes no riven type we know, or no trait raises its score."""
    kind = riven_type(data, weapon)
    if kind is None:
        return None
    ctx = _Context(data, weapon, kind, recommended, bonus)
    shape = max((s for s in data.rivens.shapes if s.curse), key=lambda s: s.bonus_factor)
    usable = [t for t in kind.traits if t.effects.support == Support.FULL]
    free = rounded(ctx.free[0])
    placed = [ctx.place([ctx.roll(t, shape.bonus_factor)]) for t in usable if t.effects.effects]
    positives = sorted((p for p in placed if rounded(p.score) > free), key=_order)
    if not positives:
        return None
    best = positives[0].roll
    curses = [
        ctx.roll(t, shape.curse_factor) for t in usable if t.curse and t.tag != best.trait.tag
    ]
    negatives = sorted((ctx.place([best, c]) for c in curses), key=_order)
    return Advice(kind.name, ctx.replaces, ctx.free[0], positives, negatives)


def _key(v: tuple[float, float]) -> tuple[float, float]:
    return rounded(v[0]), rounded(v[1])


def _order(p: Scored) -> tuple[float, float, str]:
    return -rounded(p.score), -rounded(p.tie), p.roll.trait.tag


def stored(advice: Advice) -> RivenAdvice:
    """The advice as a release stores it (gamedata.builds)."""
    return RivenAdvice(
        riven_type=advice.riven_type,
        replaces=advice.replaces.unique_name if advice.replaces else None,
        slot_free=rounded(advice.slot_free),
        positives=[_stored(p) for p in advice.positives],
        negatives=[_stored(p) for p in advice.negatives],
    )


def _stored(p: Scored) -> RivenScore:
    r = p.roll
    return RivenScore(
        roll=RivenRoll(
            tag=r.trait.tag, name=r.trait.name, shown_as=r.trait.shown_as, value=r.value
        ),
        score=rounded(p.score),
    )


class _Context:
    """The gun, its riven type and its Recommended build, with one objective for every
    evaluation (its early-stop state carries over)."""

    def __init__(
        self,
        data: GameData,
        weapon: Weapon,
        kind: RivenType,
        recommended: Result,
        bonus: DamageType | None,
    ) -> None:
        self.data, self.weapon, self.kind, self.bonus = data, weapon, kind, bonus
        self.exilus, self.picks = recommended.exilus, recommended.picks
        self.objective: RankedObjective = combat_ranked(data)
        base = build_loadout(data, weapon, recommended.mods, self.exilus, self.picks, bonus)
        self.times = kill_schedule(data, base, enemies_for(data, None))  # one rule (G155)
        mods = recommended.mods
        self.replaces: Mod | None = None
        if len(mods) >= REGULAR_SLOTS:  # no empty slot: free the one that costs least
            self.replaces = max(
                mods, key=lambda m: _key(self.score([x for x in mods if x is not m]))
            )
        self.base = [m for m in mods if m is not self.replaces]
        self.free = self.score(self.base)

    def roll(self, trait: RivenTrait, factor: float) -> Roll:
        r = self.data.rivens
        value = trait_value(
            trait.coefficient, r.scale, r.max_rank, self.weapon.riven_disposition, factor
        )
        return Roll(trait, value)

    def riven(self, rolls: Sequence[Roll]) -> Mod:
        effects = [at_value(e, r.value) for r in rolls for e in r.trait.effects.effects]
        return Mod(
            unique_name=PREFIX + "+".join(f"{r.trait.tag}={r.value:.6g}" for r in rolls),
            name=f"{self.kind.name} Riven",
            category=self.weapon.mod_category,
            compat_name=self.kind.name,
            polarity=None,  # capacity is not checked (module docstring)
            rarity=Rarity.RIVEN,
            base_drain=self.kind.base_drain,
            fusion_limit=self.data.rivens.max_rank,
            is_utility=False,
            exilus=False,
            mod_set=None,
            family=None,
            description="",
            level_stats=[],
            effects=Effects(support=Support.FULL, effects=effects, unparsed=[]),
            compatibility_tags=self.kind.compatibility_tags,
            incompatibility_tags=self.kind.incompatibility_tags,
            compat_class=self.kind.compat_class,
            texture_location=None,
        )

    def score(self, mods: list[Mod]) -> tuple[float, float]:
        """At the mods' best element order, like the search (`layout.orders`); no capacity
        check."""
        return max(
            (
                self.objective(
                    replace(
                        build_loadout(
                            self.data, self.weapon, o, self.exilus, self.picks, self.bonus
                        ),
                        kill_times=self.times,
                    )
                )
                for o in orders(mods)
            ),
            key=_key,
        )

    def place(self, rolls: Sequence[Roll]) -> Scored:
        """The riven of `rolls` in the free slot; ranked as its last roll."""
        score, tie = self.score([*self.base, self.riven(rolls)])
        return Scored(rolls[-1], score, tie)

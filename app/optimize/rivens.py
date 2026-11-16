"""Riven advice for the Recommended build (PLAN G15, G95): which traits to look for.

A riven is scored as one more mod: its traits at the average roll, rank 8, no polarity
(full drain). Single traits are ranked with the riven in the Recommended build's weakest
slot (the slot whose swap scores best, or an empty one), at the strongest per-trait factor;
negatives by how little they cost next to the best single trait. Every riven shape is then
tried over the best positives and the most harmless negatives, at most one element trait per
riven (its place in the element order is the riven's slot); the best few are re-searched
with the riven kept in the build.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations

from app.domain import compatibility
from app.domain.effects import DamageType, Stat, Support
from app.domain.rivens import at_value, trait_value
from app.gamedata.models import Effects, Mod, Weapon
from app.gamedata.rivens import RivenShape, RivenTrait, RivenType
from app.gamedata.store import GameData
from app.optimize.layout import orders
from app.optimize.scoring import Ranked, choices, combat_mods, combat_ranked, scored
from app.optimize.search import MAX_EVALUATIONS, REGULAR_SLOTS, Option, Result, rounded, search

TOP_POSITIVES = 6
TOP_NEGATIVES = 4
SHOWN_SINGLES = 5
RESEARCHED = 3
PREFIX = "riven:"  # uniqueName of a riven scored as a mod


@dataclass(frozen=True)
class Roll:
    trait: RivenTrait
    value: float  # signed: a curse is negative


@dataclass(frozen=True)
class Placed:
    rolls: tuple[Roll, ...]
    mods: list[Mod]  # the Recommended build with the riven in its weakest slot, slot order
    score: tuple[float, float]  # objective, tie-break


@dataclass(frozen=True)
class Advice:
    riven_type: str
    without: float  # the Recommended build's score
    singles: list[Placed]  # best single traits first
    rolls: tuple[Roll, ...]  # the advised riven
    build: Result  # re-searched with that riven (its mod among `build.mods`)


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
    data: GameData,
    weapon: Weapon,
    recommended: Result,
    bonus: DamageType | None = None,
    budget: int = MAX_EVALUATIONS // 4,
) -> Advice | None:
    """None: the gun takes no riven type we know, or no trait changes its score."""
    kind = riven_type(data, weapon)
    if kind is None:
        return None
    ctx = _Context(data, weapon, kind, recommended, bonus)
    usable = [t for t in kind.traits if t.effects.support == Support.FULL]
    top = max(s.bonus_factor for s in data.rivens.shapes)
    singles = sorted(
        (ctx.place((ctx.roll(t, top),)) for t in usable if t.effects.effects),
        key=_order,
    )
    if not singles or rounded(singles[0].score[0]) <= rounded(ctx.without[0]):
        return None
    best = singles[0].rolls[0].trait
    positives = [p.rolls[0].trait for p in singles[:TOP_POSITIVES]]
    curse_shape = max((s for s in data.rivens.shapes if s.curse), key=lambda s: s.bonus_factor)
    negatives = [
        p.rolls[1].trait
        for p in sorted(
            (
                ctx.place(
                    (
                        ctx.roll(best, curse_shape.bonus_factor),
                        ctx.roll(t, curse_shape.curse_factor),
                    )
                )
                for t in usable
                if t.tag != best.tag
            ),
            key=_order,
        )[:TOP_NEGATIVES]
    ]
    tried = sorted(
        (
            ctx.place(rolls)
            for shape in data.rivens.shapes
            for rolls in _rivens(ctx, shape, positives, negatives)
        ),
        key=_order,
    )
    builds = [(ctx.research(p, budget), p) for p in tried[:RESEARCHED]]
    build, placed = max(builds, key=lambda bp: rounded(bp[0].score))
    return Advice(kind.name, ctx.without[0], singles[:SHOWN_SINGLES], placed.rolls, build)


def _rivens(
    ctx: "_Context",
    shape: RivenShape,
    positives: Sequence[RivenTrait],
    negatives: Sequence[RivenTrait],
) -> list[tuple[Roll, ...]]:
    out = []
    for chosen in combinations(positives, shape.bonus):
        if sum(_element(t) for t in chosen) > 1:
            continue
        bonus = tuple(ctx.roll(t, shape.bonus_factor) for t in chosen)
        if not shape.curse:
            out.append(bonus)
            continue
        tags = {t.tag for t in chosen}
        out += [(*bonus, ctx.roll(n, shape.curse_factor)) for n in negatives if n.tag not in tags]
    return out


def _element(t: RivenTrait) -> bool:
    return any(e.stat == Stat.ELEMENT for e in t.effects.effects)


def _order(p: Placed) -> tuple[float, float, tuple[str, ...]]:
    return -rounded(p.score[0]), -rounded(p.score[1]), tuple(r.trait.tag for r in p.rolls)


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
        self.base, self.exilus, self.picks = recommended.mods, recommended.exilus, recommended.picks
        self.objective: Ranked = combat_ranked(data)
        self.without = self.score(self.base, self.picks)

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
            category=self.weapon.category,
            compat_name=self.kind.name,
            polarity=None,  # G95: counted without a polarity
            rarity="RIVEN",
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

    def score(self, mods: list[Mod], picks: Sequence[Option]) -> tuple[float, float]:
        """At the mods' best element order, like the search (`layout.orders`)."""
        return max(
            (
                scored(self.data, self.weapon, self.objective, o, self.exilus, picks, self.bonus)
                for o in orders(mods)
            ),
            key=lambda v: (rounded(v[0]), rounded(v[1])),
        )

    def place(self, rolls: tuple[Roll, ...]) -> Placed:
        riven = self.riven(rolls)
        options = [[*self.base[:i], riven, *self.base[i + 1 :]] for i in range(len(self.base))]
        if len(self.base) < REGULAR_SLOTS:
            options.append([*self.base, riven])
        best = max(
            ((self.score(m, self.picks), m) for m in options),
            key=lambda sm: (rounded(sm[0][0]), rounded(sm[0][1])),
        )
        return Placed(rolls, best[1], best[0])

    def research(self, placed: Placed, budget: int) -> Result:
        """The Recommended search again with this riven kept: a mod set without it scores 0."""
        riven = next(m for m in placed.mods if m.unique_name.startswith(PREFIX))
        pool = [*combat_mods(self.data, self.weapon, None), riven]

        def score(
            regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
        ) -> tuple[float, float]:
            if riven not in regular:
                return 0.0, 0.0
            return scored(
                self.data, self.weapon, self.objective, regular, exilus, picks, self.bonus
            )

        found = search(pool, score, budget, choices(self.data, self.weapon), [placed.mods])
        if rounded(found.score) >= rounded(placed.score[0]):
            return found
        # The budget ran out before the climb passed the start (it starts with no arcane
        # or perks): the riven in the Recommended build stands.
        return Result(
            placed.mods, self.exilus, self.picks, placed.score[0], "best_found", found.evaluations
        )

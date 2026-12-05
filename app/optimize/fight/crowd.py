"""Combat score over a crowd (faction and Recommended builds): each target's own fight plus
the area damage its shots deal to the enemies around it, as kill rates (`domain.crowd`).

The enemies around are the target's kind at the primer's crowd density and cap
(`domain.crowd`), in rings out to each area's radius. In a ring an enemy takes the shot's
AoE parts at their average falloff on direct damage, with its own status rolls
(Area_of_Effect:35); within a DoT's area radius, the Gas and Electricity ticks of the
target's procs (`StatusRules.area_ticks`); inside the Blast radius, the target's Blast stacks
that detonate at the cap and those live when it dies (Blast_Damage:23, :65); all at its own
debuffs, at `crowd_density` inside a lingering cloud (G164). AoE parts with no known radius
stay on the target; normal-form stretches (`timeline.cycle`) add the normal form's AoE parts.

An enemy around with Blast stacks of its own detonates too, at the cap while it lives and
when it dies (Blast_Damage:46-59): on the target when inside the Blast radius, and on its
other neighbours in reach (`ring_neighbours`). A burst deals damage only, no stacks (PLAN
G163). One pass: the rings' deaths are their fights without the rings' bursts; the
target's, its fight with them.
"""

from dataclasses import dataclass, replace

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import INDEX, TYPES, Event, Outcome, Target, fight
from app.domain.enemies.crowd import (
    DENSITY,
    MAX_PRIMED,
    crowd_cost,
    crowd_density,
    ring_falloff,
    ring_neighbours,
)
from app.domain.enemies.faction import Faction
from app.domain.status.blast import BlastStack, blast_bursts, blast_detonations, blast_live
from app.domain.status.rules import StatusRules
from app.domain.weapons.headshot import Head
from app.domain.weapons.melee import disc_area, enemies_hit
from app.gamedata.enemies import Enemy, FactionModifiers
from app.optimize.fight.area import Area, aoe_parts, area_of
from app.optimize.fight.combat import (
    Combat,
    Horizon,
    Key,
    combat,
    combined,
    fight_target,
    group_key,
)
from app.optimize.fight.conditions import Resolved, resolve
from app.optimize.fight.loadout import Loadout
from app.optimize.fight.timeline import Timeline
from app.optimize.fight.timeline.area_ticks import AreaTicks, capped
from app.optimize.fight.timeline.cycle import normal_form

BLAST = DamageType.BLAST


@dataclass(frozen=True)
class Ring:
    enemies: float  # in the ring
    events: list[Event]  # area damage one of them takes
    on: Timeline | None  # its AoE timeline (debuffs); None: no AoE part reaches it
    burst: bool  # inside the Blast radius


@dataclass(frozen=True)
class Around:
    """Area damage around a target of one timeline group."""

    rings: list[Ring]
    stacks: list[BlastStack]  # the target's Blast stacks (`blast_hits`)
    fuses: list[float]  # s, each stack's
    cap: int
    radial: float  # radial burst per stack hit
    neighbours: list[list[float]]  # `ring_neighbours`; empty: no ring has Blast stacks
    target: AreaTicks  # its `own_events` are the target's fight


def crowd_combat(
    lo: Loadout,
    enemies: list[Enemy],
    factions: list[FactionModifiers],
    rules: StatusRules,
    horizon: Horizon | None = None,
) -> Combat:
    """`combat` with each enemy's cost taken over the crowd; unchanged without area damage."""
    single = combat(lo, enemies, factions, rules, horizon)
    crowd = _Crowd(lo, rules, single.conditions)
    modifiers = {f.faction: f.modifiers for f in factions}
    results = []
    for r in single.enemies:
        around = crowd.around(group_key(lo, r.enemy))
        if not around.rings:
            results.append(r)
            continue
        target = fight_target(r.enemy, modifiers[r.enemy.faction])
        death = _death(around, r.outcome.ttk)
        fights = [fight(_with(ring, death), target) for ring in around.rings]
        if around.neighbours:
            bursts = [
                _bursts(ring, o.ttk, around.radial)
                for ring, o in zip(around.rings, fights, strict=True)
            ]
            outcome = crowd.target_fight(group_key(lo, r.enemy), bursts, target, r.outcome)
            r, death = replace(r, outcome=outcome), _death(around, outcome.ttk)
            fights = [
                fight(_with(ring, death, _near(around.neighbours[i], bursts)), target)
                for i, ring in enumerate(around.rings)
            ]
        rings = zip(around.rings, fights, strict=True)
        costs = [(ring.enemies, o.cost) for ring, o in rings if o.removed > 0]
        if costs:
            r = replace(r, crowd=crowd_cost(r.outcome.cost, costs), around=tuple(costs))
        results.append(r)
    return combined(results, single.conditions)


class _Crowd:
    """Area damage around a target per timeline group, made once per build."""

    def __init__(self, lo: Loadout, rules: StatusRules, conditions: Resolved) -> None:
        """`conditions`: `combat`'s, resolved for the form's own aim."""
        self.lo, self.rules = lo, rules
        self.area = area_of(aoe_parts(lo))
        self.normal: Area | None = None  # the normal form's, for its stretches in the fight
        self.found: dict[Key, Around] = {}
        self.resolved: dict[bool, Resolved] = {lo.mark is not None: conditions}
        self.own: dict[Key, tuple[Timeline, list[Event]]] = {}  # the target's own timeline

    def _key(self, key: Key) -> tuple[Resolved, Key]:
        head, bane = key
        on_head = head is not None
        if on_head not in self.resolved:
            self.resolved[on_head] = resolve(self.lo, on_head)
        res = self.resolved[on_head]
        return res, Key(head, _bane(res, bane))

    def around(self, key: Key) -> Around:
        res, key = self._key(key)
        if key not in self.found:
            self.found[key] = self._make(res, *key)
        return self.found[key]

    def target_fight(
        self, key: Key, bursts: list[list[tuple[float, float]]], target: Target, alone: Outcome
    ) -> Outcome:
        """The target's fight with the bursts of the rings inside the Blast radius; `alone`
        when none lands by its kill."""
        around = self.around(key)
        hits = [
            (t, ring.enemies * v)
            for ring, b in zip(around.rings, bursts, strict=True)
            if ring.burst
            for t, v in b
        ]
        if not any(alone.ttk is None or t <= alone.ttk for t, _ in hits):
            return alone
        res, key = self._key(key)
        if key not in self.own:
            kept = around.target.own_events()
            tl = around.target if kept is not None else Timeline(self.lo, res, *key, self.rules)
            self.own[key] = tl, kept if kept is not None else tl.events()
        tl, events = self.own[key]
        extra = _stamped([_blast_event(t, v) for t, v in hits], tl)
        return fight(sorted([*events, *extra], key=lambda e: e.time), target)

    def _make(self, res: Resolved, head: Head | None, bane: Faction | None) -> Around:
        tl = AreaTicks(self.lo, res, head, bane, self.rules)
        chain = tl.chain()
        if len(chain) > 1 and self.normal is None:
            self.normal = area_of(aoe_parts(normal_form(self.lo)))
        kinds = [t for t in (*tl.reach, BLAST) if any(p.procs.get(t) for p in chain)]
        busy = bool(tl.times and kinds)
        ticks = capped(tl.events(), tl) if busy else []
        stacks, fuses = (tl.blast_stacks, tl.blast_fuses) if busy else ([], [])
        blast = tl.rules.blast
        bursts = [
            _blast_event(t, blast.radial * v) for t, v in blast_bursts(stacks, fuses, tl.blast_cap)
        ]
        segments = [(self.area if p.lo is self.lo else self.normal, tuple(p.times)) for p in chain]
        areas = [(a, times) for a, times in segments if a is not None and times]
        reaching = {r for k, r in tl.reach.items() if k in kinds} if ticks else set()
        burst = blast.radius_m if stacks else None
        reach = max((end for a, _ in areas for _, end, _ in a.radii), default=None)
        cloud = max((a.cloud_m for a, _ in areas if a.cloud_m), default=None)
        rings: list[Ring] = []
        inner, reached = 0.0, 1.0  # the target itself
        for outer in sorted({r for r in (reach, burst, *reaching) if r}):
            n = max(reached, enemies_hit(crowd_density(outer, cloud), disc_area(outer), MAX_PRIMED))
            events, on = self._blast(areas, inner, outer, bane)
            kept = {k for k, r in tl.reach.items() if k in kinds and r >= outer}
            if ticks and kept:
                events += _stamped(_only(ticks, kept), on)
            inside = burst is not None and burst >= outer
            if inside:
                events += _stamped(bursts, on)
            if n > reached and (events or inside):
                rings.append(Ring(n - reached, sorted(events, key=lambda e: e.time), on, inside))
            inner, reached = outer, n
        near = enemies_hit(DENSITY, disc_area(blast.radius_m), MAX_PRIMED) - 1
        sizes, within = [r.enemies for r in rings], [r.burst for r in rings]
        stacked = any(r.on is not None and r.on.blast_stacks for r in rings)
        neighbours = ring_neighbours(near, sizes, reached - 1, within) if stacked else []
        return Around(rings, stacks, fuses, tl.blast_cap, blast.radial, neighbours, tl)

    def _blast(
        self,
        areas: list[tuple[Area, tuple[float, ...]]],
        inner: float,
        outer: float,
        bane: Faction | None,
    ) -> tuple[list[Event], Timeline | None]:
        """AoE part damage on one enemy of the ring and its timeline; none outside. An Incarnon
        gun's stretches chain in time order, each in its form's AoE parts."""
        chain: list[Timeline] = []
        for area, times in areas:
            shares = [ring_falloff(s, e, red, inner, outer) for s, e, red in area.radii]
            if not any(shares):
                continue
            hits = [
                replace(h, damage={t: v * share for t, v in h.damage.items()})
                for h, share in zip(area.res.shot.hits, shares, strict=True)
            ]
            res = replace(area.res, shot=replace(area.res.shot, hits=hits))
            before = chain[-1] if chain else None
            chain.append(Timeline(area.lo, res, None, bane, self.rules, shots=times, before=before))
            if before is not None:
                before.after = chain[-1]
        if not chain:
            return [], None
        return chain[0].events(), chain[0]


def _only(events: list[Event], kept: set[DamageType]) -> list[Event]:
    """`events` with only the damage of the `kept` types."""
    return [
        replace(e, armored=[v if t in kept else 0.0 for t, v in zip(TYPES, e.armored, strict=True)])
        for e in events
    ]


def _death(around: Around, ttk: float | None) -> tuple[float, float] | None:
    """(time, radial damage) of the stacks live when the target dies; None: none or alive."""
    if ttk is None or not around.stacks:
        return None
    live = blast_live(around.stacks, around.fuses, around.cap, ttk)
    return (ttk, around.radial * live) if live > 0 else None


def _bursts(ring: Ring, death: float | None, radial: float) -> list[tuple[float, float]]:
    """(time, radial damage) of one ring enemy's own detonations up to its `death`."""
    on = ring.on
    if on is None or not on.blast_stacks:
        return []
    hits = blast_detonations(on.blast_stacks, on.blast_fuses, on.blast_cap, death)
    return [(t, radial * v) for t, v in hits]


def _near(
    counts: list[float], bursts: list[list[tuple[float, float]]]
) -> list[tuple[float, float]]:
    """The bursts one ring enemy takes: `counts` neighbours of each ring, their bursts each."""
    return [(t, n * v) for n, b in zip(counts, bursts, strict=True) if n > 0 for t, v in b]


def _with(
    ring: Ring, death: tuple[float, float] | None, near: list[tuple[float, float]] | None = None
) -> list[Event]:
    hits = [*(near or []), *([death] if death is not None and ring.burst else [])]
    if not hits:
        return ring.events
    events = _stamped([_blast_event(*h) for h in hits], ring.on)
    return sorted([*ring.events, *events], key=lambda e: e.time)


def _blast_event(t: float, damage: float) -> Event:
    armored = [0.0] * len(TYPES)
    armored[INDEX[BLAST]] = damage
    zero = [0.0] * len(TYPES)
    return Event(time=t, armored=armored, unarmored=zero, armor_kept=1.0, viral=1.0, magnetic=1.0)


def _bane(res: Resolved, bane: Faction | None) -> Faction | None:
    """Bane enters only through the hits' faction multipliers (as `combat`'s groups)."""
    return bane if bane and any(bane in h.faction_multiplier for h in res.shot.hits) else None


def _stamped(events: list[Event], on: Timeline | None) -> list[Event]:
    """`events` at the debuffs `on` keeps on the enemy (none without it)."""
    out = []
    for e in events:
        d = on.debuffs_at(e.time) if on else None
        out.append(
            replace(
                e,
                armor_kept=d.armor_kept if d else 1.0,
                viral=d.viral if d else 1.0,
                magnetic=d.magnetic if d else 1.0,
            )
        )
    return out

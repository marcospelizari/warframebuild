"""Combat score over a crowd (faction and Recommended builds): each target's own fight plus
the area damage its shots deal to the enemies around it, as kill rates (`domain.crowd`).

The enemies around are the target's kind at the primer's crowd density and cap
(`optimize.primer`), in rings out to each area's radius. In a ring an enemy takes the shot's
AoE parts at their average falloff on direct damage, with its own status rolls
(Area_of_Effect:35); within a DoT's area radius, the Gas and Electricity ticks of the
target's procs (`StatusRules.area_ticks`); inside the Blast radius, the target's Blast stacks
that detonate at the cap and those live when it dies (Blast_Damage:23, :65); all at its own
debuffs. AoE parts with no known radius stay on the target. An Incarnon Form that reverts
(`optimize.revert`) adds its normal form's AoE parts after the last charge.
"""

from bisect import bisect_right
from dataclasses import dataclass, replace

from app.domain.combat import INDEX, TYPES, Event, fight
from app.domain.crowd import (
    crowd_cost,
    kept_share,
    ring_falloff,
)
from app.domain.effects import DamageType, Faction
from app.domain.headshot import Head
from app.domain.hit import AttackStats
from app.domain.melee import disc_area, enemies_hit
from app.domain.status import blast_bursts, blast_live, dot_ticks
from app.domain.status_rules import StatusRules
from app.gamedata.enemies import Enemy, FactionModifiers
from app.gamedata.models import Attack
from app.optimize.combat import Combat, Horizon, Key, combat, combined, fight_target, group_key
from app.optimize.conditions import Resolved, resolve
from app.optimize.head import AOE
from app.optimize.landed import TIME_EPS
from app.optimize.loadout import Loadout
from app.optimize.primer import DENSITY, MAX_PRIMED
from app.optimize.revert import normal_form
from app.optimize.timeline import Timeline

BLAST = DamageType.BLAST


@dataclass
class AreaTicks(Timeline):
    """The target's timeline keeping only its `area_ticks` DoT ticks, what reaches around it.
    Its `blast_stacks` are the target's."""

    def __post_init__(self) -> None:
        super().__post_init__()
        self.reach = self.rules.area_ticks  # DoT type -> radius, m

    def _add(
        self, t: float, dt: DamageType, v: float, *, slash: bool = False, cinematic: bool = False
    ) -> None:
        if slash and dt in self.reach:
            super()._add(t, dt, v, slash=slash, cinematic=cinematic)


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
    stacks: list[tuple[float, float, float]]  # the target's Blast stacks (`blast_hits`)
    fuses: list[float]  # s, each stack's
    cap: int
    radial: float  # radial burst per stack hit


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
        fights = [(ring.enemies, fight(_with(ring, death), target)) for ring in around.rings]
        costs = [(n, o.cost) for n, o in fights if o.removed > 0]
        results.append(replace(r, crowd=crowd_cost(r.outcome.cost, costs)) if costs else r)
    return combined(results, single.conditions)


def aoe_parts(lo: Loadout) -> Loadout | None:
    """`lo` with only its AoE parts that have a radius (WFCD falloff end); None: none."""
    parts: list[tuple[AttackStats, Attack | None]] = [
        (s, a) for s, a in lo.parts if a is not None and a.shot_type == AOE and _end(a)
    ]
    return replace(lo, parts=parts) if parts else None


def _end(a: Attack) -> float | None:
    return a.falloff.end if a.falloff is not None else None


class _Crowd:
    """Area damage around a target per timeline group, made once per build."""

    def __init__(self, lo: Loadout, rules: StatusRules, conditions: Resolved) -> None:
        """`conditions`: `combat`'s, resolved for the form's own aim."""
        self.lo, self.rules = lo, rules
        self.area = _area(aoe_parts(lo))
        self.normal: Area | None = None  # the normal form's, once a timeline reverts to it
        self.found: dict[Key, Around] = {}
        self.resolved: dict[bool, Resolved] = {lo.mark is not None: conditions}

    def around(self, key: Key) -> Around:
        head, bane = key
        on_head = head is not None
        if on_head not in self.resolved:
            self.resolved[on_head] = resolve(self.lo, on_head)
        res = self.resolved[on_head]
        key = (head, _bane(res, bane))
        if key not in self.found:
            self.found[key] = self._make(res, *key)
        return self.found[key]

    def _make(self, res: Resolved, head: Head | None, bane: Faction | None) -> Around:
        tl = AreaTicks(self.lo, res, head, bane, self.rules)
        after = tl.after
        if after is not None and self.normal is None:
            self.normal = _area(aoe_parts(normal_form(self.lo)))
        procs = [tl.procs, *([after.procs] if after else [])]
        kinds = [t for t in (*tl.reach, BLAST) if any(p.get(t) for p in procs)]
        busy = bool(tl.times and kinds)
        ticks = _capped(tl.events(), tl) if busy else []
        stacks, fuses = (tl.blast_stacks, tl.blast_fuses) if busy else ([], [])
        blast = tl.rules.blast
        bursts = [
            _blast_event(t, blast.radial * v) for t, v in blast_bursts(stacks, fuses, tl.blast_cap)
        ]
        segments = [(self.area, tuple(tl.times))]
        if after is not None:
            segments.append((self.normal, tuple(after.times)))
        areas = [(a, times) for a, times in segments if a is not None and times]
        reaching = {r for k, r in tl.reach.items() if k in kinds} if ticks else set()
        burst = blast.radius_m if stacks else None
        reach = max((end for a, _ in areas for _, end, _ in a.radii), default=None)
        rings: list[Ring] = []
        inner, reached = 0.0, 1.0  # the target itself
        for outer in sorted({r for r in (reach, burst, *reaching) if r}):
            n = enemies_hit(DENSITY, disc_area(outer), MAX_PRIMED)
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
        return Around(rings, stacks, fuses, tl.blast_cap, blast.radial)

    def _blast(
        self,
        areas: list[tuple["Area", tuple[float, ...]]],
        inner: float,
        outer: float,
        bane: Faction | None,
    ) -> tuple[list[Event], Timeline | None]:
        """AoE part damage on one enemy of the ring and its timeline; none outside. A form
        that reverts adds the normal form's AoE parts after its last charge."""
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
        if not chain:
            return [], None
        if len(chain) > 1:
            chain[0].after = chain[1]
        return chain[0].events(), chain[0]


@dataclass(frozen=True)
class Area:
    """A form's AoE parts that have a radius, resolved, and their radii after radius mods:
    (falloff start, end, reduction) each."""

    lo: Loadout
    res: Resolved
    radii: list[tuple[float, float, float]]


def _area(lo: Loadout | None) -> Area | None:
    if lo is None:
        return None
    res = resolve(lo, False)
    out = []
    for hit, (_, a) in zip(res.shot.hits, lo.parts, strict=True):
        assert a is not None and a.falloff is not None and a.falloff.end
        grow = 1 + hit.blast_radius
        start = (a.falloff.start or 0.0) * grow
        out.append((start, a.falloff.end * grow, a.falloff.reduction or 0.0))
    return Area(lo, res, out)


def _capped(events: list[Event], tl: AreaTicks) -> list[Event]:
    """Area ticks with at most `instances_max` live instances of a type on the target, the
    form's and the reverted normal form's together."""
    parts = [tl, *([tl.after] if tl.after is not None and tl.after.times else [])]
    for dt, cap in tl.rules.instances_max.items():
        dot = tl.dots.get(dt)
        if dot is None or not any(p.procs.get(dt) for p in parts):
            continue
        each = [
            (p.procs[dt], dot_ticks(dot, p.window[dt], p.shot.hits[0].status_duration), p.times)
            for p in parts
            if p.procs.get(dt)
        ]
        out = []
        for e in events:
            live = sum(
                n * (bisect_right(ts, e.time + TIME_EPS) - bisect_right(ts, e.time - k + TIME_EPS))
                for n, k, ts in each
            )
            armored = list(e.armored)
            armored[INDEX[dt]] *= kept_share(live, cap)
            out.append(replace(e, armored=armored))
        events = out
    return events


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


def _with(ring: Ring, death: tuple[float, float] | None) -> list[Event]:
    if death is None or not ring.burst:
        return ring.events
    event = _stamped([_blast_event(*death)], ring.on)
    return sorted([*ring.events, *event], key=lambda e: e.time)


def _blast_event(t: float, damage: float) -> Event:
    armored = [0.0] * len(TYPES)
    armored[INDEX[BLAST]] = damage
    return Event(t, armored, [0.0] * len(TYPES), 1.0, 1.0, 1.0)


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

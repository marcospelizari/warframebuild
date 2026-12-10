"""Kill stacks from the build's own kills (PLAN G154, G155).

The score's enemies are fought from 0 stacks as a clump of `CLUMP` of each kind, one kind
after another, stacks carried over (TESTS.md protocol: 20 Heavy Gunners). Each target fight
runs at the stacks it holds then: each kill-stack effect plays its timer over the kills
before it, through the fight's own length (`ramp_stacks`). A fight ends with its kills: the
target and, of each group around it, n x own / max(cost, own) (G128, the rate `crowd_cost`
counts). An enemy's cost is its clump's time per kill. A target fight that starts at the
same stacks and length as the one before repeats it, so the rest of its clump is counted
without fighting again (`_repeats`). A fight off this clock (no kill-stack effects, or set
kill times) is an Incarnon gauge form's cycle average (`off_clock`, G165). A gauge gun's
cycle or normal form alone is kept per faction (`per_faction`, G166).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace

from app.domain.enemies.combat import Outcome
from app.domain.mods.conditions import KillTimes, StackTimers
from app.gamedata.enemies import Enemy
from app.optimize.fight.combat import Combat, EnemyResult, combined
from app.optimize.fight.conditions import kill_triggered, met_kills
from app.optimize.fight.loadout import Loadout
from app.optimize.fight.timeline.cycle import form_share

CLUMP = 20  # enemies of each kind
SETTLE = 3  # fights at most per target fight: its length sets its stacks
TOLERANCE = 0.05  # relative length change that ends them

Fight = Callable[[Loadout, list[Enemy]], Combat]


def kill_stacked(lo: Loadout) -> bool:
    """`lo` has an effect its kills trigger (its entries as `resolve` counts them)."""
    aiming = lo.mark is not None
    entries = lo.aimed() if aiming else lo.named
    return kill_triggered((e for _, e in entries), met_kills(lo.kill_triggers, aiming))


@dataclass
class _Clock:
    """Kills from 0 stacks so far: all of them and the targets' own (one per fight)."""

    now: float = 0.0
    kills: list[tuple[float, float]] = field(default_factory=list)
    heads: list[tuple[float, float]] = field(default_factory=list)
    timers: StackTimers = field(default_factory=StackTimers)  # the kill lists only grow

    def fights(self, length: float, per: float, left: float) -> float:
        """Fights of `length` s killing `per` each, to at most `left` kills; the kills."""
        n = min(left, per)
        self.now += length * n / per
        self.kills.append((self.now, n))
        self.heads.append((self.now, n / per))
        return n

    def held(self) -> tuple[object, ...] | None:
        """The stacks every timer holds now (`StackTimers.held`)."""
        return self.timers.held(self.now, len(self.kills), len(self.heads))

    def times(self, window_s: float | None = None, start_s: float = 0.0) -> KillTimes:
        window = self.now if window_s is None else window_s
        return KillTimes(tuple(self.kills), window, start_s, tuple(self.heads), self.timers)


def clumped(lo: Loadout, enemies: list[Enemy], fight: Fight) -> Combat:
    """`fight` over `enemies` in clumps from 0 stacks; one fight without kill-stack
    effects. The result carries its kill times."""
    if not kill_stacked(lo):
        c = off_clock(lo, enemies, fight)
        return replace(c, kill_times=steady(c))
    clock = _Clock()
    results: list[EnemyResult] = []
    repeats = _repeats(lo)
    for e in enemies:
        start, left, length = clock.now, float(CLUMP), None
        before: tuple[object, ...] | None = None
        while left > 0:
            r = _settled(lo, e, clock, length, fight)
            now = (length, clock.held()) if repeats else None
            length = r.outcome.cost
            left -= clock.fights(length, _per_fight(r), left)
            if now is not None and now[1] is not None and now == before:
                while left > 0:  # each next fight starts as this one: the same fight
                    left -= clock.fights(length, _per_fight(r), left)
            before = now
        results.append(replace(r, crowd=(clock.now - start) / CLUMP))
    times = clock.times()
    held = fight(replace(lo, kill_times=times), enemies).conditions  # mean stacks, shown
    return replace(combined(results, held), kill_times=times)


def off_clock(lo: Loadout, enemies: list[Enemy], fight: Fight) -> Combat:
    """`fight` where it joins no cycle clock: for an Incarnon form with a gauge, the fight
    from the lead-in and from the form's start, weighted by their shares of its cycle
    (G165); otherwise the one fight."""
    share = form_share(lo)
    c = fight(lo, enemies)
    if share is None:
        return c
    f = fight(replace(lo, form_start=True), enemies)
    mixed = [_mixed(a, b, share) for a, b in zip(c.enemies, f.enemies, strict=True)]
    return replace(combined(mixed, c.conditions), kill_times=c.kill_times)


def per_faction(cycled: Combat, normal: Combat) -> Combat:
    """Each faction's cheaper side, by its mean cost (G166). One side kept everywhere: that
    combat. Else the kept results in enemy order, with the conditions of the side keeping
    more factions (ties: `cycled`) and kill times joined from the kept clumps."""
    keeps = {f: normal.factions[f] < cost for f, cost in cycled.factions.items()}
    won = sum(keeps.values())  # factions the normal form keeps
    if won == 0:
        return cycled
    if won == len(keeps):
        return normal
    sides = (cycled, normal)
    picks = [int(keeps[r.enemy.faction]) for r in cycled.enemies]
    pairs = zip(picks, cycled.enemies, normal.enemies, strict=True)
    results = [(c, n)[p] for p, c, n in pairs]
    shown = normal if 2 * won > len(keeps) else cycled
    times = [s.kill_times for s in sides]
    joined = _joined(times[0], times[1], picks) if times[0] and times[1] else None
    aimed = frozenset(f for f, k in keeps.items() if f in sides[k].aimed)
    return replace(combined(results, shown.conditions), kill_times=joined, aimed=aimed)


def _joined(a: KillTimes, b: KillTimes, picks: Sequence[int]) -> KillTimes:
    """Enemy i's clump of kills from `a` (pick 0) or `b` (1), each after the last kept."""
    clumps = (_clumps(a), _clumps(b))
    clock = _Clock()
    for i, p in enumerate(picks):
        start, end, kills, heads = clumps[p][i]
        shift = clock.now - start
        clock.kills += [(t + shift, n) for t, n in kills]
        clock.heads += [(t + shift, n) for t, n in heads]
        clock.now = end + shift
    return clock.times()


_Kills = tuple[tuple[float, float], ...]


def _clumps(t: KillTimes) -> list[tuple[float, float, _Kills, _Kills]]:
    """`t`'s clumps (`_Clock` order, `CLUMP` kills each): start, end, kills and head kills."""
    out: list[tuple[float, float, _Kills, _Kills]] = []
    start, first, left = 0.0, 0, float(CLUMP)
    for i, (time, n) in enumerate(t.kills):
        left -= n  # as `clumped` counts them down: exactly 0 at a clump's end
        if left <= 0:
            out.append((start, time, t.kills[first : i + 1], t.head[first : i + 1]))
            start, first, left = time, i + 1, float(CLUMP)
    return out


def _mixed(lead: EnemyResult, form: EnemyResult, share: float) -> EnemyResult:
    """`lead` and `form` weighted by `share` (the form's); a group around in both alike."""

    def mix(a: float, b: float) -> float:
        return (1 - share) * a + share * b

    a, b = lead.outcome, form.outcome
    ttk = mix(a.ttk, b.ttk) if a.ttk is not None and b.ttk is not None else None
    outcome = Outcome(
        ttk, mix(a.removed, b.removed), mix(a.cost, b.cost), mix(a.overkill, b.overkill)
    )
    crowd = lead.crowd
    if lead.crowd is not None and form.crowd is not None:
        crowd = mix(lead.crowd, form.crowd)
    around = lead.around
    pairs = list(zip(lead.around, form.around, strict=False))
    if len(lead.around) == len(form.around) and all(x[0] == y[0] for x, y in pairs):
        around = tuple((x[0], mix(x[1], y[1])) for x, y in pairs)
    return replace(lead, outcome=outcome, crowd=crowd, around=around)


def _repeats(lo: Loadout) -> bool:
    """A target fight reads the clock only through its stacks: not an Incarnon form with a
    gauge, whose fight also reads its place in the form cycle (`KillTimes.phase`)."""
    return lo.fired.gauge is None


def steady(c: Combat) -> KillTimes:
    """`c`'s kills in clumps when stacks change no fight."""
    clock = _Clock()
    for r in c.enemies:
        left = float(CLUMP)
        while left > 0:
            left -= clock.fights(r.outcome.cost, _per_fight(r), left)
    return clock.times()


def _settled(
    lo: Loadout, e: Enemy, clock: _Clock, length: float | None, fight: Fight
) -> EnemyResult:
    """The target fight from `clock.now`, at the stacks its own length gives."""
    guess = length or 1.0
    for _ in range(SETTLE):
        times = clock.times(guess, clock.now)
        r = fight(replace(lo, kill_times=times), [e]).enemies[0]
        cost = r.outcome.cost
        if not clock.kills or abs(cost - guess) <= TOLERANCE * cost:
            break
        guess = cost
    return r


def _per_fight(r: EnemyResult) -> float:
    own = r.outcome.cost
    return 1.0 + sum(n * own / max(cost, own) for n, cost in r.around)

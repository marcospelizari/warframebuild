"""Kill stacks from the build's own kills (PLAN G154, G155).

The score's enemies are fought from 0 stacks as a clump of `CLUMP` of each kind, one kind
after another, stacks carried over (TESTS.md protocol: 20 Heavy Gunners). Each target fight
runs at the stacks it holds then: each kill-stack effect plays its timer over the kills
before it, through the fight's own length (`ramp_stacks`). A fight ends with its kills: the
target and, of each group around it, n x own / max(cost, own) (G128, the rate `crowd_cost`
counts). An enemy's cost is its clump's time per kill.
"""

from collections.abc import Callable
from dataclasses import replace

from app.domain.mods.conditions import KillTimes
from app.gamedata.enemies import Enemy
from app.optimize.fight.combat import Combat, EnemyResult, combined
from app.optimize.fight.loadout import Loadout

CLUMP = 20  # enemies of each kind
SETTLE = 3  # fights at most per target fight: its length sets its stacks
TOLERANCE = 0.05  # relative length change that ends them

Fight = Callable[[Loadout, list[Enemy]], Combat]


def kill_stacked(lo: Loadout) -> bool:
    """`lo` has an effect its kills trigger."""
    kills = lo.kill_triggers
    return any(e.when.trigger in kills for _, entry in lo.named for e in entry.effects)


def clumped(lo: Loadout, enemies: list[Enemy], fight: Fight) -> Combat:
    """`fight` over `enemies` in clumps from 0 stacks; one fight without kill-stack
    effects. The result carries its kill times."""
    if not kill_stacked(lo):
        c = fight(lo, enemies)
        return replace(c, kill_times=steady(c))
    kills: list[tuple[float, float]] = []
    now = 0.0
    results: list[EnemyResult] = []
    for e in enemies:
        start, left, length = now, float(CLUMP), None
        while left > 0:
            r = _settled(lo, e, kills, now, length, fight)
            length, per = r.outcome.cost, _per_fight(r)
            n = min(left, per)
            now += length * n / per
            kills.append((now, n))
            left -= n
        results.append(replace(r, crowd=(now - start) / CLUMP))
    times = KillTimes(tuple(kills), now)
    held = fight(replace(lo, kill_times=times), enemies).conditions  # mean stacks, shown
    return replace(combined(results, held), kill_times=times)


def steady(c: Combat) -> KillTimes:
    """`c`'s kills in clumps when stacks change no fight."""
    kills: list[tuple[float, float]] = []
    now = 0.0
    for r in c.enemies:
        own, per = r.outcome.cost, _per_fight(r)
        left = float(CLUMP)
        while left > 0:
            n = min(left, per)
            now += own * n / per
            kills.append((now, n))
            left -= n
    return KillTimes(tuple(kills), now)


def _settled(
    lo: Loadout,
    e: Enemy,
    kills: list[tuple[float, float]],
    now: float,
    length: float | None,
    fight: Fight,
) -> EnemyResult:
    """The target fight from `now`, at the stacks its own length gives."""
    guess = length or 1.0
    for _ in range(SETTLE):
        times = KillTimes(tuple(kills), guess, now)
        r = fight(replace(lo, kill_times=times), [e]).enemies[0]
        cost = r.outcome.cost
        if not kills or abs(cost - guess) <= TOLERANCE * cost:
            break
        guess = cost
    return r


def _per_fight(r: EnemyResult) -> float:
    own = r.outcome.cost
    return 1.0 + sum(n * own / max(cost, own) for n, cost in r.around)

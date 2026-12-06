"""Weird-build flags (wiki buildAll_10 §2): builds whose numbers look like a model error, so a
run stops before its release is used. Rules, per build kind (Max, Recommended, faction,
Single-target, Primer, frame; melee per mode):

1. score change against the previous release over `CHANGE` times the kind's median change,
   up or down; `what_if` builds (another element's build re-scored) are left out, now and
   before: they move whenever element 1's build changes (G140); so are gun kill-time builds
   that killed no enemy by the cap before (every cost over CAP_S): their cost was `CAP_S / f`
   from the share removed, floored (`domain.enemies.combat`), no base for a ratio;
2. a gun crowd build (Recommended, faction, frame) re-scored: its kill rate over the crowd
   over MAX_PRIMED times the same build's on the target alone, which the crowd model cannot
   reach (`crowd_ratio`, G128);
3. score not finite and positive, where it was before (or the build is new): a score that
   stays 0 is not flagged on every run.

Rules 2 and 3 need no previous release and run without one (every build is new); there a
Primer at 0 is not flagged: a gun with no AoE part primes nothing.
"""

import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import CAP_S
from app.domain.enemies.crowd import MAX_PRIMED
from app.gamedata.builds import WHAT_IF, Build, WeaponBuilds
from app.gamedata.melee.builds import MeleeWeaponBuilds
from app.gamedata.store import GameData, load
from app.optimize.build_tasks import SearchKind
from app.optimize.fight.combat import Combat, combined
from app.optimize.fight.crowd import crowd_combat
from app.optimize.fight.loadout import loadout
from app.pipeline import stored
from app.pipeline.search_pool import Stored

CHANGE = 4.0


class RowKind(StrEnum):
    """A build kind for the medians: finer than `SearchKind` (Recommended, factions, frame
    and Single-target are all combat searches)."""

    MAX = SearchKind.MAX.value
    PRIMER = SearchKind.PRIMER.value
    RECOMMENDED = "recommended"
    FACTION = "faction"
    FRAME = "frame"
    SINGLE_TARGET = "single_target"
    MELEE_RECOMMENDED = "melee_recommended"
    MELEE_FACTION = "melee_faction"
    MELEE_SINGLE_TARGET = "melee_single_target"


Ratio = Callable[[WeaponBuilds, DamageType | None, str | None, Build], float]


class Flagged(RuntimeError):
    """A run stopped on weird builds; `--accept-flags` runs it on after review."""

    def __init__(self, found: list["Flag"]) -> None:
        lines = "\n".join(f.line() for f in found)
        super().__init__(
            f"{len(found)} weird builds (wiki buildAll_10 §2), review them, then run again with "
            f"--accept-flags if they are real:\n{lines}"
        )
        self.found = found


@dataclass(frozen=True)
class Row:
    """One build's numbers: `kind` groups builds for the medians; `label` names the build."""

    slug: str
    label: str
    kind: RowKind
    score: float
    ratio: float | None = None  # crowd / one-target kill rate (`crowd_ratio`); None: not scored
    what_if: bool = False  # re-scored, not searched: rule 1 skips it (G140)
    killed: bool = True  # False: no enemy killed by the cap; rule 1 skips it as a baseline


@dataclass(frozen=True)
class Flag:
    slug: str
    label: str
    rule: int
    detail: str

    def line(self) -> str:
        return f"{self.slug} {self.label}: rule {self.rule}, {self.detail}"


def rows(stored: Stored, ratio: Ratio | None = None) -> Iterator[Row]:
    """`ratio`: re-scores each gun crowd build for rule 2 (None: no rule 2)."""
    if isinstance(stored, MeleeWeaponBuilds):
        yield from _melee(stored)
    else:
        yield from _guns(stored, ratio)


def _guns(w: WeaponBuilds, ratio: Ratio | None) -> Iterator[Row]:
    for v in w.variants:
        at = v.element.value if v.element else "-"
        crowd: list[tuple[RowKind, str, str | None, Build]] = [
            (RowKind.RECOMMENDED, "Recommended", None, v.recommended)
        ]
        crowd += [(RowKind.FACTION, f, f, b) for f, b in sorted(v.factions.items())]
        if v.frame is not None:
            crowd.append((RowKind.FRAME, "frame", None, v.frame))
        yield Row(w.slug, f"{at} Max", RowKind.MAX, v.max.score)
        for kind, name, faction, b in crowd:
            r = ratio(w, v.element, faction, b) if ratio else None
            yield Row(w.slug, f"{at} {name}", kind, b.score, r, b.status == WHAT_IF, _killed(b))
        if v.single_target is not None:
            b = v.single_target
            yield Row(
                w.slug, f"{at} Single-target", RowKind.SINGLE_TARGET, b.score, killed=_killed(b)
            )
        if v.primer is not None:
            yield Row(w.slug, f"{at} Primer", RowKind.PRIMER, v.primer.score)


def _melee(w: MeleeWeaponBuilds) -> Iterator[Row]:
    for b in w.builds:
        at = f"{b.mode} {b.element.value if b.element else '-'}"
        if b.single_target:
            yield Row(w.slug, f"{at} Single-target", RowKind.MELEE_SINGLE_TARGET, b.score)
        elif b.faction is None:
            yield Row(w.slug, f"{at} Recommended", RowKind.MELEE_RECOMMENDED, b.score)
        else:
            yield Row(w.slug, f"{at} {b.faction}", RowKind.MELEE_FACTION, b.score)


def crowd_ratio(c: Combat) -> float:
    """`crowd_combat`'s kill rate over the crowd / on the target alone, same loadout: at most
    MAX_PRIMED, the target and the enemies around it, each group dying at most once per
    target fight (G128)."""
    own = combined([replace(r, crowd=None) for r in c.enemies], c.conditions)
    return own.score / c.score


def crowd_ratios(data: GameData) -> Ratio:
    """Rule 2's re-score of a stored gun build over its enemies (every one, or its
    faction's)."""

    def ratio(w: WeaponBuilds, bonus: DamageType | None, faction: str | None, b: Build) -> float:
        weapon = data.weapon_by_slug[w.slug]
        lo = loadout(
            weapon,
            [data.mod_by_id[m] for m in b.mods],
            bonus,
            data.incarnon_by_id.get(weapon.unique_name),
            b.perks,
            arcane=data.arcane_by_id[b.arcane] if b.arcane else None,
            sets=data.set_by_id,
            exilus=data.mod_by_id[b.exilus] if b.exilus else None,
        )
        enemies = [e for e in data.enemies if faction is None or e.faction == faction]
        return crowd_ratio(crowd_combat(lo, enemies, data.factions, data.status_rules))

    return ratio


def flags(
    new: Iterable[Stored], old: Mapping[str, Stored] | None, ratio: Ratio | None = None
) -> list[Flag]:
    """Every flag on `new`'s builds; `old`: the previous release's builds by slug (rule 1
    skips builds it does not have; None: no previous release); `ratio`: rule 2's re-score
    (`crowd_ratios`)."""
    now = [r for s in new for r in rows(s, ratio)]
    if old is None:
        return check(
            now, {(r.slug, r.label): 0.0 for r in now if r.kind == RowKind.PRIMER and r.score == 0}
        )
    before = [r for s in old.values() for r in rows(s)]
    return check(
        now,
        {(r.slug, r.label): r.score for r in before},
        _what_ifs(before),
        frozenset((r.slug, r.label) for r in before if not r.killed),
    )


def check(
    now: list[Row],
    before: Mapping[tuple[str, str], float],
    what_if_before: frozenset[tuple[str, str]] = frozenset(),
    killed_nothing_before: frozenset[tuple[str, str]] = frozenset(),
) -> list[Flag]:
    """`flags` on rows; `before`: the previous score by (slug, label); `what_if_before`: the
    previous release's `what_if` builds, out of rule 1 like this release's;
    `killed_nothing_before`: its builds that killed no enemy by the cap, whose floored cost
    (`CAP_S / f`) is no baseline."""
    out = [
        Flag(r.slug, r.label, 3, f"score {r.score}")
        for r in now
        if not _sane(r.score) and _sane(before.get((r.slug, r.label), 1.0))
    ]
    sane = [r for r in now if _sane(r.score)]
    change: dict[str, list[tuple[Row, float]]] = defaultdict(list)
    for r in sane:
        b = before.get((r.slug, r.label))
        if r.what_if or (r.slug, r.label) in what_if_before:
            continue
        if b is not None and _sane(b) and (r.slug, r.label) not in killed_nothing_before:
            change[r.kind].append((r, r.score / b))
    for kind, pairs in sorted(change.items()):
        median = statistics.median(x for _, x in pairs)
        for r, x in pairs:
            if x > CHANGE * median or x < median / CHANGE:
                detail = f"x{x:.3g} against the previous release, {kind} median x{median:.3g}"
                out.append(Flag(r.slug, r.label, 1, detail))
    for r in sane:
        if r.ratio is not None and r.ratio > MAX_PRIMED * (1 + 1e-9):
            detail = f"crowd kill rate x{r.ratio:.3g} the one-target rate, above {MAX_PRIMED:g}"
            out.append(Flag(r.slug, r.label, 2, detail))
    return sorted(out, key=lambda f: (f.slug, f.label, f.rule))


def _what_ifs(rows: Iterable[Row]) -> frozenset[tuple[str, str]]:
    return frozenset((r.slug, r.label) for r in rows if r.what_if)


def _killed(b: Build) -> bool:
    """A kill-time build killed an enemy by the cap (no costs: not a kill-time build)."""
    return not b.costs or min(b.costs.values()) <= CAP_S


def _sane(score: float) -> bool:
    return math.isfinite(score) and score > 0


def of_release(folder: Path, baseline: Path | None, accept: bool) -> list[Flag]:
    """A written release's flags against `baseline` (None: rules 2 and 3 only); `Flagged` on
    any, unless `accept`."""
    new = stored.every(folder)
    ratio = crowd_ratios(load(folder / "gamedata"))
    old = stored.every(baseline, set(new)) if baseline is not None else None
    found = flags(new.values(), old, ratio)
    if found and not accept:
        raise Flagged(found)
    return found


def lines(found: list[Flag], baseline: Path | None) -> list[str]:
    against = f"against {baseline.name}" if baseline is not None else "(no previous release)"
    head = f"weird-build flags {against}: {len(found)}"
    return [head, *(f"accepted: {f.line()}" for f in found)]

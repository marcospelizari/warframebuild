"""Incarnon perks with Warframe-state effects (PLAN G118): outside the frame build those
effects are dropped and their text lines listed as not modelled."""

from collections.abc import Iterable

from app.domain.mods.conditions import frame_kept
from app.domain.mods.effects import Support
from app.gamedata.incarnon import Incarnon
from app.gamedata.models import Effects, Perk


def without_frame(incarnon: Incarnon) -> Incarnon:
    """`incarnon` with every frame-marked effect dropped; unchanged when it has none."""
    perks = [_dropped(p) for p in incarnon.perks]
    if all(a is b for a, b in zip(perks, incarnon.perks, strict=True)):
        return incarnon
    return incarnon.model_copy(update={"perks": perks})


def conditions(perks: Iterable[Perk]) -> list[str]:
    """The Warframe states the perks' effects need, first spelling of each, in order."""
    seen: dict[str, str] = {}
    for p in perks:
        for e in p.effects.effects:
            if e.when.frame is not None:
                seen.setdefault(e.when.frame.casefold(), e.when.frame)
    return list(seen.values())


def _dropped(p: Perk) -> Perk:
    kept = [e for e in p.effects.effects if frame_kept(e)]
    if len(kept) == len(p.effects.effects):
        return p
    heads = tuple(f"with {c.casefold()}" for c in conditions([p]))
    lines = [t for t in p.text if t.casefold().startswith(heads) and t not in p.effects.unparsed]
    unparsed = [*p.effects.unparsed, *lines]
    support = Support.PARTIAL if kept else Support.UNSUPPORTED
    effects = Effects(
        support=support,
        effects=kept,
        unparsed=unparsed,
        requires_trigger=p.effects.requires_trigger,
        note=p.effects.note,
    )
    return p.model_copy(update={"effects": effects})

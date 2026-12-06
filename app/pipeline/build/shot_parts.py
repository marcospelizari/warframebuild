"""The normal-form shot's parts: the first WFCD attack and its AoE children (wiki module
`AttackParentIndex`), each scored with its own stats, when DE's summary damage is exactly
their sum per damage type. Otherwise the shot stays DE's summary as one part, and a gun
with children is listed for review."""

from app.domain.damage.damage_type import DamageType
from app.domain.weapons.kinds import ShotType
from app.gamedata.incarnon import Incarnon
from app.gamedata.models import Attack, Weapon

# WFCD attack damage has at most 2 decimals; DE's summary is float32 (Kuva Ogris Blast
# 348.99997). Half the last WFCD digit; the closest mismatch is 9 (Acceltra).
TOLERANCE = 0.005


def apply(guns: list[Weapon], incarnon: list[Incarnon]) -> tuple[list[Weapon], list[str]]:
    """Guns with `shot_parts`, and the names of guns whose children are not split."""
    form_parts = {i.unique_name: set(i.attacks) for i in incarnon}
    out, left = [], []
    for w in guns:
        own = [a for a in w.attacks if a.name not in form_parts.get(w.unique_name, set())]
        kids = children(own)
        if not kids:
            out.append(w)
            continue
        parts = [own[0], *kids]
        if all(a.shot_type == ShotType.AOE for a in kids) and sums_to(w.damage, parts):
            out.append(w.model_copy(update={"shot_parts": [a.name for a in parts]}))
        else:
            left.append(w.name)
            out.append(w)
    return out, left


def children(own: list[Attack]) -> list[Attack]:
    """The attacks whose module parent is the first attack."""
    return [a for a in own[1:] if a.parent == own[0].name] if own else []


def sums_to(summary: dict[DamageType, float], parts: list[Attack]) -> bool:
    total: dict[DamageType, float] = {}
    for a in parts:
        for t, v in a.damage.items():
            total[t] = total.get(t, 0.0) + v
    return all(
        abs(total.get(t, 0.0) - summary.get(t, 0.0)) <= TOLERANCE for t in total.keys() | summary
    )

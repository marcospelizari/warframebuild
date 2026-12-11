"""Incarnon Form and evolution perks joined to melee weapons by name (PLAN G99): the saved
Genesis table ("Mk1-Bo" is DE's "MK1-Bo": names compare casefolded) and native pages, and
each weapon's own form mechanic from reference/melee_incarnon.json."""

from collections import defaultdict
from typing import Any

from pydantic import ValidationError

from app.gamedata.melee.weapons import FormMechanic, MeleeIncarnon, MeleeWeapon
from app.gamedata.models import Perk
from app.parse.incarnon import met_conditions, parse_perk
from app.pipeline.build.effects import Overrides
from app.pipeline.build.inputs import require_cites, require_verified
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wiki.incarnon import FORM_TIER, RawPerk

FORM = "Incarnon Form"  # overrides.json key suffix of a weapon's EVO1 row
FILE = "melee_incarnon.json"
SCORING = {"scored", "stats", "not_counted"}
_ROW = {"name", "scoring", "mechanic", "text", "source", "verified", "to_check"}
_SCORE = {"note", "slam", "slam_efficiency", "slam_field", "finisher", "converts"}


def apply(
    raw: list[RawPerk],
    melee: list[MeleeWeapon],
    overrides: Overrides,
    table: dict[str, Any],
    titles: dict[str, str],
    excluded: frozenset[str] = frozenset(),
) -> list[MeleeWeapon]:
    """Each Incarnon melee weapon with its form, perks and mechanic row; one without all of
    them fails, as does a row of no Incarnon melee weapon (rows of `excluded` ones are kept).
    `titles`: saved wiki stems."""
    by_name = {w.name.casefold(): w for w in melee if w.incarnon}
    rows: dict[str, list[RawPerk]] = defaultdict(list)
    for r in raw:
        if (w := by_name.get(r.weapon.casefold())) is not None:
            rows[w.unique_name].append(r)
    mechanics = _mechanics(table, {w.unique_name: w for w in by_name.values()}, titles, excluded)
    out: list[MeleeWeapon] = []
    for w in melee:
        if not w.incarnon:
            out.append(w)
            continue
        found = rows.get(w.unique_name, [])
        forms = [r for r in found if r.tier == FORM_TIER]
        if len(forms) != 1 or len(found) < 2:
            raise RefreshError(f"{w.name}: Incarnon melee without one EVO1 row and its perks")
        perks = [r for r in found if r.tier != FORM_TIER]
        mechanic = mechanics[w.unique_name]
        evolutions = _evolutions(w, forms[0], perks, overrides, mechanic)
        slam = w.slam or mechanic.slam
        out.append(w.model_copy(update={"evolutions": evolutions, "slam": slam}))
    return out


def _mechanics(
    table: dict[str, Any],
    weapons: dict[str, MeleeWeapon],
    titles: dict[str, str],
    excluded: frozenset[str],
) -> dict[str, FormMechanic]:
    found: dict[str, Any] = {u: r for u, r in table.get("weapons", {}).items() if u not in excluded}
    missing = sorted(weapons[u].name for u in weapons.keys() - found.keys())
    stray = sorted(found.keys() - weapons.keys())
    if missing or stray:
        raise RefreshError(f"reference/{FILE}: no row for {missing}; rows of no weapon {stray}")
    out = {}
    for uid, row in found.items():
        require_verified(row, FILE, uid)
        require_cites(row.get("source"), FILE, uid, titles)
        unknown = set(row) - _ROW - _SCORE
        if unknown or row.get("name") != weapons[uid].name or row.get("scoring") not in SCORING:
            raise RefreshError(
                f"reference/{FILE} {uid}: name {weapons[uid].name!r}, scoring one of "
                f"{sorted(SCORING)}, no unknown keys {sorted(unknown)}"
            )
        if not all(isinstance(row.get(k), str) and row[k].strip() for k in ("mechanic", "text")):
            raise RefreshError(f"reference/{FILE} {uid}: `mechanic` and `text` are required")
        scoring = {k: v for k, v in row.items() if k in _SCORE}
        if row["scoring"] != "scored" and set(scoring) - {"note"}:
            raise RefreshError(f"reference/{FILE} {uid}: scoring fields on a row not scored")
        try:
            out[uid] = FormMechanic(
                counted=row["scoring"] == "scored",
                text=row["text"],
                note=scoring.get("note"),
                slam=scoring.get("slam", False),
                slam_efficiency=scoring.get("slam_efficiency", 0.0),
                slam_field=scoring.get("slam_field"),
                finisher=scoring.get("finisher"),
                converts=scoring.get("converts", {}),
            )
        except ValidationError as error:
            raise RefreshError(f"reference/{FILE} {uid}: {error}") from error
    return out


def _evolutions(
    w: MeleeWeapon,
    form: RawPerk,
    perks: list[RawPerk],
    overrides: Overrides,
    mechanic: FormMechanic,
) -> MeleeIncarnon:
    parsed, _ = parse_perk(form.lines, [], melee=True)
    out: list[Perk] = []
    met: dict[str, list[str]] = {}
    for r in perks:
        parsed_perk, scope = parse_perk(r.lines, r.notes, melee=True)
        text = r.lines + r.notes
        effects = overrides.apply(f"{w.unique_name}#{r.name}", parsed_perk, text)
        out.append(Perk(tier=r.tier, name=r.name, form=scope, text=text, effects=effects))
        if conditions := met_conditions(r.lines):
            met[r.name] = conditions
    names = {p.name for p in out}
    loop = mechanic.finisher
    if loop and not {loop.stun_perk, *loop.damage_perks} <= names:
        raise RefreshError(f"reference/{FILE} {w.name}: finisher perks not among its perks")
    return MeleeIncarnon(
        form=overrides.apply(f"{w.unique_name}#{FORM}", parsed, form.lines),
        perks=out,
        met=met,
        mechanic=mechanic,
    )

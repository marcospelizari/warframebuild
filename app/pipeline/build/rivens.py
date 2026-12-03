"""DE riven traits + reference/rivens.json -> riven types for the riven advice (PLAN G95)."""

from typing import Any

from pydantic import ValidationError

from app.domain.mods.rivens import TraitValue
from app.gamedata.rivens import Rivens, RivenShape, RivenTrait, RivenType
from app.pipeline.build.effects import parsed
from app.pipeline.build.inputs import require_cites, require_verified
from app.pipeline.errors import RefreshError
from app.pipeline.sources.de_text import clean_text
from app.pipeline.sources.export_plus import ExportPlus, known

FILE = "rivens.json"
VALUE = "|val|"
_KEYS = {
    "about",
    "verified",
    "source",
    "scale",
    "max_rank",
    "types",
    "shapes",
    "spliced",
    "no_curse",
}


def build(
    table: dict[str, Any],
    upgrades: list[dict[str, Any]],
    plus: ExportPlus,
    titles: dict[str, str],
) -> Rivens:
    if set(table) != _KEYS:
        raise RefreshError(f"reference/{FILE}: keys must be {sorted(_KEYS)}")
    require_verified(table, FILE, "rivens")
    require_cites(table["source"], FILE, "rivens", titles)
    by_id = {u["uniqueName"]: u for u in upgrades}
    spliced, no_curse = set(table["spliced"]), set(table["no_curse"])
    types = []
    for name, row in table["types"].items():
        veiled, unveiled = (by_id.get(row.get(k, "")) for k in ("veiled", "unveiled"))
        if veiled is None or unveiled is None or "upgradeEntries" not in unveiled:
            raise RefreshError(f"reference/{FILE} {name}: riven not in DE ExportUpgrades")
        entries = unveiled["upgradeEntries"]
        unknown = (spliced | no_curse) - {e["tag"] for e in entries}
        if unknown:
            raise RefreshError(f"reference/{FILE} {name}: tags not in DE: {unknown}")
        tags = plus.mod_tags.get(veiled["uniqueName"])
        drain = plus.mod_drain.get(unveiled["uniqueName"])
        if drain is None or drain[1] != table["max_rank"]:
            raise RefreshError(
                f"reference/{FILE} {name}: export-plus drain/rank {drain} does not match "
                f"max_rank {table['max_rank']}"
            )
        types.append(
            RivenType(
                name=name,
                base_drain=drain[0],
                compat_class=plus.mod_compat.get(veiled["uniqueName"]),
                compatibility_tags=known(tags.compatibility, name) if tags else None,
                incompatibility_tags=known(tags.incompatibility, name) if tags else None,
                traits=[
                    _trait(e, name, e["tag"] not in no_curse)
                    for e in entries
                    if e["tag"] not in spliced
                ],
            )
        )
    try:
        shapes = [RivenShape(**s) for s in table["shapes"]]
        return Rivens(scale=table["scale"], max_rank=table["max_rank"], shapes=shapes, types=types)
    except (ValidationError, TypeError) as error:
        raise RefreshError(f"reference/{FILE}: {error}") from error


def _trait(entry: dict[str, Any], riven: str, curse: bool) -> RivenTrait:
    """The first value carries the text; any other must be the same value without text
    (Fire Rate's bow copy: the text says x2 for Bows)."""
    first, *rest = entry["upgradeValues"]
    if any(v.get("locTag") or v["value"] != first["value"] for v in rest):
        raise RefreshError(f"{riven} riven {entry['tag']}: values differ, format changed")
    text = clean_text(first["locTag"])
    name, kind = _shape(text, f"{riven} riven {entry['tag']}")
    unit = text.replace(VALUE, "x2" if kind == TraitValue.FACTOR else "+100")
    return RivenTrait(
        tag=entry["tag"],
        name=name,
        shown_as=kind,
        coefficient=abs(first["value"]),
        effects=parsed([unit]),
        curse=curse,
    )


def _shape(text: str, where: str) -> tuple[str, TraitValue]:
    """DE's `|val|% Critical Chance` / `|val| Damage to Corpus` / `|val| Punch Through` ->
    the name and how its value reads (faction damage x(1 + v), Riven_Mods:1019)."""
    if text.startswith(f"{VALUE}% "):
        return text.removeprefix(f"{VALUE}% "), TraitValue.PERCENT
    if text.startswith(f"{VALUE} "):
        name = text.removeprefix(f"{VALUE} ")
        return name, TraitValue.FACTOR if name.startswith("Damage to ") else TraitValue.PLAIN
    raise RefreshError(f"{where}: {text!r} does not start with {VALUE}")

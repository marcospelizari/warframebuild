"""Incarnon Form and evolution perks joined to melee weapons by name (PLAN G99): the saved
Genesis table ("Mk1-Bo" is DE's "MK1-Bo": names compare casefolded) and native pages."""

from collections import defaultdict

from app.gamedata.melee import MeleeIncarnon, MeleeWeapon
from app.gamedata.models import Perk
from app.parse.incarnon import met_conditions, parse_perk
from app.pipeline.build.effects import Overrides
from app.pipeline.errors import RefreshError
from app.pipeline.sources.wiki_incarnon import FORM_TIER, RawPerk

FORM = "Incarnon Form"  # overrides.json key suffix of a weapon's EVO1 row


def apply(raw: list[RawPerk], melee: list[MeleeWeapon], overrides: Overrides) -> list[MeleeWeapon]:
    """Each Incarnon melee weapon with its form and perks; one without both fails."""
    by_name = {w.name.casefold(): w for w in melee if w.incarnon}
    rows: dict[str, list[RawPerk]] = defaultdict(list)
    for r in raw:
        if (w := by_name.get(r.weapon.casefold())) is not None:
            rows[w.unique_name].append(r)
    out: list[MeleeWeapon] = []
    for w in melee:
        if not w.incarnon:
            out.append(w)
            continue
        found = rows.get(w.unique_name, [])
        forms = [r for r in found if r.tier == FORM_TIER]
        if len(forms) != 1 or len(found) < 2:
            raise RefreshError(f"{w.name}: Incarnon melee without one EVO1 row and its perks")
        evolutions = _evolutions(w, forms[0], [r for r in found if r.tier != FORM_TIER], overrides)
        out.append(w.model_copy(update={"evolutions": evolutions}))
    return out


def _evolutions(
    w: MeleeWeapon, form: RawPerk, perks: list[RawPerk], overrides: Overrides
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
    return MeleeIncarnon(
        form=overrides.apply(f"{w.unique_name}#{FORM}", parsed, form.lines),
        perks=out,
        met=met,
    )

import math
from dataclasses import replace

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.weapons.forms import Form
from app.gamedata.models import Arcane, Mod, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.evaluate import evaluate_loadout
from app.optimize.fight.loadout import BuildError, Loadout, loadout


def _weapon(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def _arcane(data: GameData, name: str) -> Arcane:
    return next(a for a in data.arcanes if a.name == name)


@pytest.mark.parametrize(
    ("weapon", "mods", "bonus", "code"),
    [
        ("Soma Prime", ["Serration"] * 2, None, "duplicate_mod"),
        ("Soma Prime", ["Hornet Strike"], None, "incompatible_mod"),
        ("Soma Prime", ["Serration", "Amalgam Serration"], None, "family_clash"),
        ("Soma Prime", [], DamageType.HEAT, "no_bonus_element"),
        ("Kuva Hind", [], DamageType.IMPACT, "not_supported"),
    ],
)
def test_rejected_builds(
    gamedata: GameData, weapon: str, mods: list[str], bonus: DamageType | None, code: str
) -> None:
    with pytest.raises(BuildError) as error:
        loadout(_weapon(gamedata, weapon), _mods(gamedata, *mods), bonus)
    assert error.value.code == code


def test_at_most_eight_mods(gamedata: GameData) -> None:
    rifle = [m for m in gamedata.mods.mods if m.category == "primary" and m.family is None]
    with pytest.raises(BuildError, match="at most 8"):
        loadout(_weapon(gamedata, "Soma Prime"), rifle[:9])


@pytest.mark.parametrize(
    ("perks", "code"),
    [
        (["Nope"], "unknown_perk"),
        (["Fortifying Bloodshed", "Fortress Salvo"], "perk_tier_clash"),
    ],
)
def test_rejected_perks(gamedata: GameData, perks: list[str], code: str) -> None:
    soma = _weapon(gamedata, "Soma Prime")
    with pytest.raises(BuildError) as error:
        loadout(soma, [], incarnon=gamedata.incarnon_by_id[soma.unique_name], perks=perks)
    assert error.value.code == code


def test_perks_need_an_incarnon_weapon(gamedata: GameData) -> None:
    with pytest.raises(BuildError, match="not an Incarnon"):
        loadout(_weapon(gamedata, "Kuva Hind"), [], perks=["Fortifying Bloodshed"])


def test_arcane_must_fit_the_gun(gamedata: GameData) -> None:
    with pytest.raises(BuildError) as error:
        loadout(_weapon(gamedata, "Lex Prime"), [], arcane=_arcane(gamedata, "Primary Merciless"))
    assert error.value.code == "incompatible_arcane"


@pytest.mark.parametrize(
    ("gun", "mod", "ok"),
    [
        ("Lenz", "Split Flights", False),  # CRPBOW (Split_Flights:47-56)
        ("Nunchasa", "Split Flights", False),  # reference/weapon_tags.json (Nunchasa:28)
        ("Paris Prime", "Split Flights", True),
        ("Aksondol", "Semi-Pistol Cannonade", True),  # SEMI_AUTO from reference/weapon_tags.json
        ("Braton Prime", "Semi-Rifle Cannonade", False),  # needs SEMI_AUTO
        ("Soma Prime", "Shell Shock", False),  # Shotgun_Mods:1: primary shotguns only
        ("Hek", "Shell Shock", True),
        ("Vulkar Wraith", "Lasting Purity", True),  # Vulkar augment: every Vulkar
        ("Vectis Prime", "Lasting Purity", False),
        ("Ignis Wraith", "Tainted Mag", True),  # assault rifle (in-game check)
        ("Rubico Prime", "Tainted Mag", False),  # snipers are not assault rifles
        ("Paris Prime", "Serration", True),  # Bow:7: bows take Rifle mods
        ("Kunai", "Hornet Strike", True),  # thrown: Pistol mods
    ],
)
def test_mod_fits_the_gun(gamedata: GameData, gun: str, mod: str, ok: bool) -> None:
    w, mods = _weapon(gamedata, gun), _mods(gamedata, mod)
    if ok:
        loadout(w, mods)
        return
    with pytest.raises(BuildError) as error:
        loadout(w, mods)
    assert error.value.code == "incompatible_mod"


def test_vigilante_set_bonus_counts_the_pieces_on_the_gun(gamedata: GameData) -> None:
    """DE set stats: +5% crit tier upgrade per equipped piece (saved Critical_Hit:415)."""
    names = ("Vigilante Armaments", "Vigilante Fervor", "Vigilante Offense")
    lo = loadout(_weapon(gamedata, "Soma Prime"), _mods(gamedata, *names), sets=gamedata.set_by_id)
    assert lo.sets == ["Vigilante set (3/6)"]
    assert lo.shot(lo.body_bonuses()).hits[0].crit_upgrade_chance == pytest.approx(0.15)


def test_set_mod_needs_its_set(gamedata: GameData) -> None:
    with pytest.raises(ValueError, match="mod set"):
        loadout(_weapon(gamedata, "Soma Prime"), _mods(gamedata, "Vigilante Armaments"))


def test_bonus_share_defaults_to_max_and_takes_a_roll(gamedata: GameData) -> None:
    hind = _weapon(gamedata, "Kuva Hind")
    top = hind.bonus_element.max_share  # type: ignore[union-attr]
    assert loadout(hind, [], DamageType.HEAT).bonus_element == (DamageType.HEAT, top)
    assert loadout(hind, [], DamageType.HEAT, share=0.4).bonus_element == (DamageType.HEAT, 0.4)
    for bad in (0.0, top + 0.01):
        with pytest.raises(BuildError) as error:
            loadout(hind, [], DamageType.HEAT, share=bad)
        assert error.value.code == "bad_bonus_share"


def test_start_holds_no_kill_triggers(gamedata: GameData) -> None:
    lo = loadout(_weapon(gamedata, "Soma Prime"), [])
    assert lo.kill_triggers and not replace(lo, kills_held=False).kill_triggers


def _torid(data: GameData, split: bool, form: Form = "normal", perk: bool = True) -> Loadout:
    """Torid, with a "+51 base damage" perk unless `perk` is False; `split=False`: DE's
    summary as one part."""
    w = _weapon(data, "Torid")
    w = w if split else w.model_copy(update={"shot_parts": []})
    inc = data.incarnon_by_id[w.unique_name]
    perks = ["Final Fusillade"] if perk else []
    return loadout(w, _mods(data, "Serration", "Point Strike"), None, inc, perks, form)


def test_a_split_shot_deals_the_summarys_damage_per_shot(gamedata: GameData) -> None:
    """Grenade + its Poison Cloud, each with its own stats; with no "+N base" perk, summed
    they are DE's summary."""
    split, summary = _torid(gamedata, True, perk=False), _torid(gamedata, False, perk=False)
    assert [a.name for _, a in split.parts if a] == ["Grenade Impact", "Poison Cloud"]
    assert len(summary.parts) == 1
    hits = split.shot(split.body_bonuses()).hits
    [whole] = summary.shot(summary.body_bonuses()).hits
    for t, v in whole.arsenal_damage.items():
        assert math.fsum(h.arsenal_damage.get(t, 0.0) for h in hits) == pytest.approx(v)
    assert math.fsum(h.average_shot() for h in hits) == pytest.approx(whole.average_shot())
    assert evaluate_loadout(split).hit == evaluate_loadout(summary).hit  # arsenal: summary


def test_a_lingering_cloud_ticks_four_times_per_shot(gamedata: GameData) -> None:
    """Pox's Poison Cloud: 4 ticks over 4 s (saved Damage_over_Time:83), each a whole hit;
    the impact stays one hit, and the arsenal still shows DE's summary."""
    w = _weapon(gamedata, "Pox")
    lo = loadout(w, [], None, None, [])
    impact, cloud = (a for _, a in lo.parts)
    assert impact is not None and cloud is not None
    assert (impact.ticks, cloud.ticks) == (1, 4)
    one, four = lo.shot(lo.body_bonuses()).hits
    assert four.multishot == pytest.approx(4 * one.multishot)
    assert evaluate_loadout(lo).hit.arsenal_damage == pytest.approx(w.damage)


def test_a_base_damage_perk_adds_to_every_part(gamedata: GameData) -> None:
    """In-game arsenal, Prisma Angstrum with Paladin Virtue (+75): impact 200 -> 275 and
    explosion 250 -> 325 scale (cache/builds-to-test.md, 2026-11-30): each part gets +N."""
    lo = _torid(gamedata, True)
    plain = _torid(gamedata, True, perk=False)
    hits = lo.shot(lo.body_bonuses()).hits
    bare = plain.shot(plain.body_bonuses()).hits
    for (_, a), h, b in zip(lo.parts, hits, bare, strict=True):
        assert a is not None
        base = math.fsum(a.damage.values())
        total, before = math.fsum(h.arsenal_damage.values()), math.fsum(b.arsenal_damage.values())
        assert total / before == pytest.approx((base + 51) / base)


def test_a_gun_whose_children_do_not_sum_keeps_the_summary(gamedata: GameData) -> None:
    """Lenz: DE's summary leaves out Bubble Collapse, so the shot is not split."""
    lenz = _weapon(gamedata, "Lenz")
    assert lenz.shot_parts == []
    [(stats, attack)] = loadout(lenz, []).parts
    assert stats.damage == lenz.damage and attack == lenz.attacks[0]


def test_incarnon_form_keeps_its_own_parts(gamedata: GameData) -> None:
    split, summary = _torid(gamedata, True, "incarnon"), _torid(gamedata, False, "incarnon")
    assert split.parts == summary.parts
    inc = gamedata.incarnon_by_id[split.weapon.unique_name]
    assert [a.name for _, a in split.parts if a] == inc.attacks
    assert split.shot(split.body_bonuses()) == summary.shot(summary.body_bonuses())


def _strun(data: GameData, form: Form) -> Loadout:
    w = _weapon(data, "Strun Prime")
    return loadout(w, [], None, data.incarnon_by_id[w.unique_name], ["Brutal Edge"], form)


def test_mixed_form_perk_takes_each_form_s_lines(gamedata: GameData) -> None:
    """Strun Prime Brutal Edge (Incarnon_Evolutions:3492-3500, arsenal): normal form +4% crit
    and +4% status; Incarnon Form +4% crit on both parts, its +48% status on the impact only
    (arsenal: impact status 282%, radial attack 139.4% with +200% from mods)."""
    normal = _strun(gamedata, "normal")
    (hit,) = normal.shot(normal.body_bonuses()).hits
    assert hit.critical_chance == pytest.approx(0.24 + 0.04)
    assert hit.status_chance == pytest.approx(0.0666667 + 0.04)
    form = _strun(gamedata, "incarnon")
    impact, radial = form.shot(form.body_bonuses()).hits
    assert impact.critical_chance == radial.critical_chance == pytest.approx(0.48 + 0.04)
    assert impact.status_chance == pytest.approx(0.46 + 0.48)
    assert radial.status_chance == pytest.approx(0.46)

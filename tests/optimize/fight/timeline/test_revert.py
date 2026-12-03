import pytest

from app.domain.weapons.fire_rate import shot_times
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.fight.conditions import resolve
from app.optimize.fight.crowd import crowd_combat
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.fight.timeline import Timeline
from app.optimize.fight.timeline.revert import normal_form
from app.pipeline import predict

PERKS = ["Paladin Virtue", "Hitman's Hoard"]  # both forms; normal form only


def _gun(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _incarnon(data: GameData, gun: Weapon, perks: tuple[str, ...] = ()) -> Loadout:
    return loadout(gun, [], None, data.incarnon_by_id[gun.unique_name], perks, "incarnon")


def _charges(gun: Weapon, n: int) -> Weapon:
    """`gun` with `n` charges on its Incarnon Form attack."""
    attacks = [
        a.model_copy(update={"incarnon_charges": n}) if a.name == "Incarnon Form" else a
        for a in gun.attacks
    ]
    return gun.model_copy(update={"attacks": attacks})


def test_normal_form_keeps_the_build_with_its_own_perks(gamedata: GameData) -> None:
    gun = _gun(gamedata, "Prisma Angstrum")
    inc = gamedata.incarnon_by_id[gun.unique_name]
    only = [
        p.model_copy(update={"form": "incarnon"}) if p.name == PERKS[0] else p for p in inc.perks
    ]
    lo = loadout(gun, [], None, inc.model_copy(update={"perks": only}), PERKS, "incarnon")
    normal = normal_form(lo)
    assert [n for n, _ in lo.named] == [PERKS[0]]
    assert [n for n, _ in normal.named] == [PERKS[1]]  # a form-only perk stops
    assert normal.form == "normal" and normal.parts == loadout(gun, [], form="normal").parts
    both = normal_form(_incarnon(gamedata, gun, tuple(PERKS)))
    assert [n for n, _ in both.named] == PERKS


def test_spent_charges_revert_to_the_normal_form_without_delay(gamedata: GameData) -> None:
    """Kunai: 20 charges (module), then the normal form (Laetum:42) with a full magazine
    (Incarnon:184); no page gives a delay."""
    lo = _incarnon(gamedata, _gun(gamedata, "Kunai"))
    tl = Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules)
    assert len(tl.times) == 20
    after = tl.after
    assert after is not None and after.before is tl
    assert isinstance(after.lo, Loadout) and after.lo.form == "normal"
    normal = resolve(normal_form(lo), False).shot
    first = shot_times(normal.firing, normal.rate_factor, 10.0)[0]
    assert after.times[0] == pytest.approx(tl.times[-1] + first)
    assert tl.last_shot == after.times[-1]
    assert max(e.time for e in tl.events()) > tl.times[-1]


def test_charges_that_last_the_fight_never_revert(gamedata: GameData) -> None:
    lo = _incarnon(gamedata, _gun(gamedata, "Prisma Angstrum"))
    assert Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules).after is None


def test_the_target_keeps_the_form_s_procs_after_the_revert(gamedata: GameData) -> None:
    lo = _incarnon(gamedata, _charges(_gun(gamedata, "Prisma Angstrum"), 5))
    tl = Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules)
    assert tl.after is not None
    t, kind = tl.after.times[0], next(iter(tl.procs))
    live = tl.stacks(kind, t)
    assert live > 0
    assert tl.after.stacks(kind, t) >= live


def test_the_normal_form_s_explosions_reach_the_crowd(gamedata: GameData) -> None:
    """Prisma Angstrum's Incarnon Form has no AoE part; once it reverts, the rockets'
    explosions hit the enemies around."""
    gun = _gun(gamedata, "Prisma Angstrum")
    for n, area in ((120, False), (5, True)):
        lo = _incarnon(gamedata, _charges(gun, n))
        fights = crowd_combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
        assert any(r.crowd is not None for r in fights.enemies) is area


def test_the_heat_burn_and_sniper_combo_carry_on_after_the_revert(gamedata: GameData) -> None:
    """Heat procs of both forms keep one burn from the form's first (Heat_Damage:66), so its
    strip holds; the combo counter is the gun's, kept while hits land (Sniper_Rifle:37)."""
    gun = _charges(_gun(gamedata, "Kunai"), 5)
    mods = [predict.find_mod(gamedata, gun, n) for n in ("Heated Charge", "Barrel Diffusion")]
    lo = loadout(gun, mods, None, gamedata.incarnon_by_id[gun.unique_name], [], "incarnon")
    tl = Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules)
    tl.events()
    after = tl.after
    assert after is not None and tl.burns.starts and not after.burns.sparse
    assert after.burns.starts == tl.burns.starts[:1]
    late = tl.times[-1] + tl.burns.life + 0.5  # the form's own burn has ended by then
    kept = tl.debuffs_at(late).armor_kept
    assert late < 10 and kept < tl.debuffs_at(tl.times[-1]).armor_kept  # still burning
    assert after.combo_hits > tl.combo_hits > 0


def test_normal_form_takes_a_mixed_perk_s_normal_lines(gamedata: GameData) -> None:
    """Strun Prime Brutal Edge: after the revert its +4% status replaces the form's +48%."""
    gun = next(w for w in gamedata.weapons if w.name == "Strun Prime")
    normal = normal_form(_incarnon(gamedata, gun, ("Brutal Edge",)))
    (hit,) = normal.shot(normal.body_bonuses()).hits
    assert hit.status_chance == pytest.approx(0.0666667 + 0.04)
    assert hit.critical_chance == pytest.approx(0.24 + 0.04)

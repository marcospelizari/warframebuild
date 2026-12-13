import math

import pytest

from app.domain.weapons.fire_rate import CLICK_RATE, shots_per_magazine
from app.domain.weapons.forms import Form
from app.domain.weapons.kinds import FireTrigger
from app.gamedata.models import SpoolDown, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.loadout import loadout
from app.optimize.fight.shot import Shot
from app.pipeline import predict


def _shot(data: GameData, weapon: Weapon, mods: list[str], form: Form = "normal") -> Shot:
    lo = loadout(
        weapon,
        [predict.find_mod(data, weapon, n) for n in mods],
        None,
        data.incarnon_by_id.get(weapon.unique_name),
        [],
        form,
    )
    return lo.shot(lo.body_bonuses())


def _gun(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def test_a_full_charge_fires_the_whole_magazine(gamedata: GameData) -> None:
    """Prisma Angstrum: 3 rockets, 0.2 s each (Fire_Rate:111 "0.20/0.60 sec single/3
    rocket(s)"), one volley per magazine; each rocket is the whole split shot."""
    gun = _gun(gamedata, "Prisma Angstrum")
    volley = _shot(gamedata, gun, [])
    one = _shot(gamedata, gun.model_copy(update={"full_charge_volley": False}), [])
    assert volley.rockets == 3
    assert volley.firing.charge_time == pytest.approx(0.6)
    assert shots_per_magazine(volley.firing) == 1
    assert [h.multishot for h in volley.hits] == [3.0, 3.0]
    total = math.fsum(h.average_shot() for h in volley.hits)
    assert total == pytest.approx(3 * math.fsum(h.average_shot() for h in one.hits))
    assert _shot(gamedata, _gun(gamedata, "Angstrum"), []).firing.charge_time == pytest.approx(1.5)


def test_magazine_mods_raise_the_volley(gamedata: GameData) -> None:
    """Tainted Clip +60%: 4.8 rounds, 4 whole rockets (Prisma_Angstrum:16, :51)."""
    s = _shot(gamedata, _gun(gamedata, "Prisma Angstrum"), ["Tainted Clip"])
    assert s.magazine == pytest.approx(4.8)
    assert s.rockets == 4
    assert s.firing.charge_time == pytest.approx(0.8)
    assert shots_per_magazine(s.firing) == 1


def test_fire_rate_mods_divide_the_whole_charge(gamedata: GameData) -> None:
    """Lethal Torrent +60%: 0.6 / 1.6 s (Fire_Rate:24); 1 / (charge + 1 / fire rate) (:34)."""
    s = _shot(gamedata, _gun(gamedata, "Prisma Angstrum"), ["Lethal Torrent"])
    assert s.rockets == 3
    assert s.rate == pytest.approx(1 / (0.6 / 1.6 + 1 / 3.2))


def test_incarnon_form_fires_no_volley(gamedata: GameData) -> None:
    s = _shot(gamedata, _gun(gamedata, "Prisma Angstrum"), [], "incarnon")
    assert s.rockets == 1 and s.firing.charge_time is None


def test_incarnon_form_fires_its_own_charges(gamedata: GameData) -> None:
    """Prisma Angstrum module IncarnonCharges = 120 (Incarnon:184 own ammunition); magazine
    mods leave the charges alone (Incarnon:1113); no reload while they last."""
    gun = _gun(gamedata, "Prisma Angstrum")
    for mods in ([], ["Tainted Clip"]):
        s = _shot(gamedata, gun, mods, "incarnon")
        assert s.charges and s.magazine == 120
        assert s.firing.ends_when_empty
    assert not _shot(gamedata, gun, [], "normal").charges


def test_incarnon_form_without_charges_keeps_the_normal_magazine(gamedata: GameData) -> None:
    """Onos's Incarnon attacks list no IncarnonCharges: the normal magazine and reload."""
    gun = _gun(gamedata, "Onos")
    s = _shot(gamedata, gun, [], "incarnon")
    assert not s.charges and not s.firing.ends_when_empty
    assert s.magazine == gun.magazine_size


def _laetum(data: GameData, **form: object) -> Weapon:
    """Laetum with its Incarnon Form attack changed by `form`."""
    gun = _gun(data, "Laetum")
    attacks = [a.model_copy(update=form) if a.name == "Incarnon Form" else a for a in gun.attacks]
    return gun.model_copy(update={"attacks": attacks})


def test_an_auto_incarnon_form_of_a_semi_gun_is_not_clicked(gamedata: GameData) -> None:
    """Wiki attack Trigger "Auto" on a Semi gun (saved Laetum:63): no click cap."""
    gun = _laetum(gamedata, trigger=FireTrigger.AUTO)
    s = _shot(gamedata, gun, [], "incarnon")
    assert not s.firing.clicked and s.rate == pytest.approx(6.67)
    assert _shot(gamedata, gun, [], "normal").firing.clicked
    # No attack trigger: the gun's Semi trigger clicks.
    untold = _laetum(gamedata, trigger=None)
    assert _shot(gamedata, untold, [], "incarnon").rate == pytest.approx(CLICK_RATE)


def test_a_spooling_form_fires_at_its_mean_rate(gamedata: GameData) -> None:
    spool = SpoolDown(floor=0.6, shots=51, source="Phenmor:14")
    s = _shot(
        gamedata, _laetum(gamedata, trigger=FireTrigger.AUTO, spool_down=spool), [], "incarnon"
    )
    assert s.firing.spool == (0.6, 51)
    assert 0.6 * 6.67 < s.rate < 6.67

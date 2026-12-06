import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from app.answers.stored_answer import Answers
from app.api.app import IMG
from app.domain.enemies import crowd as domain_crowd
from app.domain.status.rules import StatusRules
from app.gamedata import versions
from app.gamedata.builds import WeaponBuilds
from app.gamedata.release import AnswerKind, Release
from app.gamedata.store import GameData, load
from app.optimize.builds import weapon_builds
from app.pipeline import release_writer
from app.pipeline.refresh import Paths
from app.pipeline.sources.wiki import incarnon as wiki_incarnon
from app.pipeline.sources.wiki import local as wiki_local

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_RAW = ROOT / "tests/fixtures/raw"
TIMED = ROOT / "tests" / "api"  # job runner limits and the API's 5 s request timeout


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Tests under `TIMED` get the `timing` mark: a loaded machine can break their clocks."""
    for item in items:
        if item.path.is_relative_to(TIMED):
            item.add_marker(pytest.mark.timing)


# Saved wiki copies stay private (G23): tests use this hand-written module in the format
# of Module:Weapons/data/<slot>, with the values of the saved pages for a few guns.
MODULE_STUBS = {
    # Rows of the saved melee module for the fixture melee weapons (G96); Tenet Exec has no
    # Polarities field (unknown in the module); Glaive Prime keeps its throw attacks.
    "Module_Weapons_data_melee": """return {
\t["Glaive Prime"] = {
\t\tAttacks = {
\t\t\t{
\t\t\t\tAttackName = "Throw",
\t\t\t\tCritChance = 0.24,
\t\t\t\tCritMultiplier = 2.2,
\t\t\t\tDamage = { Impact = 27, Puncture = 27, Slash = 126 },
\t\t\t\tFireRate = 1.25,
\t\t\t\tForcedProcs = { "Impact", "Slash" },
\t\t\t\tShotType = "Thrown",
\t\t\t\tStatusChance = 0.32,
\t\t\t},
\t\t\t{
\t\t\t\tAttackName = "Throw Bounce Explosion",
\t\t\t\tCritChance = 0.24,
\t\t\t\tCritMultiplier = 2.2,
\t\t\t\tDamage = { Blast = 296 },
\t\t\t\tFalloff = { EndRange = 4.8, Reduction = 0.4, StartRange = 0 },
\t\t\t\tFireRate = 1.25,
\t\t\t\tForcedProcs = { "Impact" },
\t\t\t\tShotType = "AoE",
\t\t\t\tStatusChance = 0.32,
\t\t\t},
\t\t\t{
\t\t\t\tAttackName = "Throw Recall Explosion",
\t\t\t\tCritChance = 0.24,
\t\t\t\tCritMultiplier = 2.2,
\t\t\t\tDamage = { Blast = 592 },
\t\t\t\tFalloff = { EndRange = 4.8, Reduction = 0, StartRange = 0 },
\t\t\t\tFireRate = 1.25,
\t\t\t\tForcedProcs = { "Impact", "Slash" },
\t\t\t\tShotType = "AoE",
\t\t\t\tStatusChance = 0.32,
\t\t\t},
\t\t},
\t\tClass = "Glaive",
\t\tInternalName = "/Lotus/Weapons/Tenno/Melee/Glaives/PrimeGlaive/PrimeGlaiveWeapon",
\t\tPolarities = { "Madurai", "Naramon" },
\t\tStancePolarity = "Naramon",
\t\tTraits = { "Prime", "Vaulted" },
\t},
\t["Skana Prime"] = {
\t\tClass = "Sword",
\t\tInternalName = "/Lotus/Weapons/Tenno/Melee/LongSword/SkanaPrime",
\t\tPolarities = { "Madurai", "Naramon" },
\t\tStancePolarity = "Madurai",
\t\tTraits = { "Prime", "Vaulted", "Founder" },
\t},
\t["Skiajati"] = {
\t\tClass = "Nikana",
\t\tInternalName = "/Lotus/Weapons/Tenno/Melee/Swords/UmbraKatana/UmbraKatana",
\t\tPolarities = { "Umbra", "Umbra" },
\t\tStancePolarity = "Madurai",
\t\tTraits = { "Tenno" },
\t},
\t["Tenet Exec"] = {
\t\tClass = "Heavy Blade",
\t\tInternalName = "/Lotus/Weapons/Tenno/Melee/Swords/CrpBigSlash/CrpBigSlash",
\t\tStancePolarity = "Madurai",
\t\tTraits = { "Corpus", "Tenet" },
\t},
}""",
    "Module_Weapons_data_primary": """return {
\t["Lanka"] = {
\t\tAttacks = {
\t\t\t{ AttackName = "Partially Charged Shot", ChargeTime = 0.33, FireRate = math.huge },
\t\t\t{ AttackName = "Charged Shot", ChargeTime = 1, FireRate = math.huge },
\t\t},
\t\tInternalName = "/Lotus/Weapons/ClanTech/Energy/Railgun",
\t\tName = "Lanka",
\t\tSniperComboMin = 2,
\t\tZoom = { "3x (+20% Critical Chance)", "8x (+50% Critical Chance)" },
\t},
\t["Convectrix"] = {
\t\tAttacks = {
\t\t\t{ AttackName = "Normal Attack" },
\t\t\t{ AttackName = "Alt-Fire" },
\t\t},
\t\tInternalName = "/Lotus/Weapons/Corpus/LongGuns/CrpSplitLaser/CrpSplitLaser",
\t\tMagazine = 70,
\t\tName = "Convectrix",
\t},
\t["Nataruk"] = {
\t\tAttacks = {
\t\t\t{ AttackName = "Quick Shot" },
\t\t\t{ AttackName = "Charged Shot", ChargeTime = 1 },
\t\t\t{ AttackName = "Perfect Shot", ChargeTime = 0.7, ExtraHeadshotDmg = -2 },
\t\t},
\t\tInternalName = "/Lotus/Weapons/Tenno/Bows/Omicrus/OmicrusPlayerWep",
\t\tMagazine = 1,
\t\tName = "Nataruk",
\t\tReload = 0.6,
\t},
}
""",
    "Module_Weapons_data_secondary": """return {
\tEpitaph = {
\t\tAttacks = {
\t\t\t{ AttackName = "Charged Shot", ChargeTime = 0.36, FireRate = 1.5,
\t\t\t\tForcedProcs = { "Impact" } },
\t\t\t{ AttackName = "Uncharged Direct Hit", FireRate = 1.5, ForcedProcs = { "Impact" } },
\t\t\t{ AttackName = "Uncharged AoE", FireRate = 1.5, ForcedProcs = { "Cold" } }, -- AoE
\t\t},
\t\tInternalName = "/Lotus/Weapons/Tenno/Pistols/TnWraitheSidearm/TnWraitheSidearmWeapon",
\t\tName = "Epitaph",
\t},
\tGrimoire = {
\t\tAttacks = {
\t\t\t{ AttackName = "Normal Attack" },
\t\t\t{ AttackName = "Normal Radial Attack" },
\t\t\t{ AttackName = "Active Attack", ForcedProcs = { "Electricity" } },
\t\t\t{ AttackName = "Active Radial Attack", ForcedProcs = { "Electricity" } },
\t\t},
\t\tInternalName = "/Lotus/Weapons/Tenno/Grimoire/TnGrimoire",
\t\tMagazine = 0,
\t\tName = "Grimoire",
\t},
}
""",
    # Module:Enemies/data/<faction>: saved values for two representative enemies.
    "Module_Enemies_grineer": """return {
\t["Lancer"] = {
\t\tGeneral = {
\t\t\tFaction = "Grineer",
\t\t\tInternalName = "/Lotus/Types/Enemies/Grineer/AIWeek/RifleLancer",
\t\t},
\t\tStats = { Health = 100, Armor = 100, BaseLevel = 1 },
\t},
}
""",
    "Module_Enemies_corpus": """return {
\t["Crewman"] = {
\t\tGeneral = {
\t\t\tFaction = "Corpus",
\t\t\tInternalName = "/Lotus/Types/Enemies/Corpus/Spaceman/AIWeek/RifleSpacemanAgent",
\t\t},
\t\tStats = { Health = 90, Shield = 120, BaseLevel = 1 },
\t},
}
""",
}
FIXTURE_ENEMIES = {"Lancer", "Crewman"}


def _body_parts_page() -> str:
    """Enemy_Body_Parts rows of the fixture enemies at their saved line numbers."""
    lines = [""] * 470
    lines[321] = "| {{E|Lancer}} || Body (1x) || Head (3x) ||"
    lines[469] = "| {{E|Crewman}} || Body (1x) || Head (3x)* ||"
    return "\n".join(lines) + "\n"


def _efficacy(faction: str) -> str:
    return "{{Quote|'''DAMAGE EFFICACY'''<br/>\n'''{{text|green|x1.5}}''' damage to " + faction


def _family_page(gun: str) -> str:
    return (
        "=== Obtained ===\n{{Checklist|\n*{{Weapon|" + gun + "}}\n}}\n"
        "===Elemental Bonus===\nbonus damage of one damage type which can either be "
        "{{D|Impact}}, {{D|Heat}} or {{D|Radiation}}, ranging from 25-60% of base damage.\n=="
    )


# Incarnon tables in the shape of the saved pages (values from them).
NATIVE_STUB = "===Evolutions===\n{|\n|}\n"
LAETUM_STUB = """==Incarnon Form==
*Incarnon Form is activated by filling the gauge. '''12''' weakpoints will completely fill the gauge.
===Evolutions===
{| class="wikitable"
! rowspan="2" | EVO4
| '''Elemental Excess'''
|
* '''+20%''' [[Status Chance]]
* '''-10%''' [[Critical Chance]]
|
* Bonuses are added after mods as a flat value.
|-
! rowspan="3" | EVO5
| '''Devouring Attrition'''
|
* '''50%''' chance to deal '''+2000%''' damage on non-critical hits
* Affects both forms.
|
* Damage bonus is '''multiplicative''' to base damage bonuses such as {{M|Hornet Strike}}.
|-
| '''Overwhelming Attrition'''
|
* On Hit that is neither Critical nor applies a Status Effect: '''+400%''' damage for 10 seconds. Stacks up to 3 times.
|
* Damage bonus is '''additive''' to base damage bonuses such as {{M|Hornet Strike}}.
* When the buff times out, one stack is lost and the buff duration resets.
|-
|}
"""  # noqa: E501 (wiki line kept whole: overrides compare the exact text)
GENESIS_STUB = """{{CustomCollapsible|Lex|Lex|expand=false|notlist=true}}
{| class="wikitable sortable stickyHeader"
! colspan="3" | Evolution
! class=unsortable | {{Weapon|Lex}}
! class=unsortable | {{Weapon|Lex Prime}}
! class=unsortable | Notes
|-
! rowspan="3" | EVO4
| style="text-align:center" | '''Critical Parallel'''
|
*Increase Base Critical Chance by '''+X'''.
*Increase Base Critical Damage Multiplier by '''+0.4x'''.
| style="text-align:center" | X = 20%
| style="text-align:center" | X = 19%
|
|-
| style="text-align:center" | '''Executioner's Dawn'''
|
*On Equip: '''+100%''' Headshot Damage for '''4s'''.
| colspan="2" style="text-align:center" | -
|
*The bonus does not apply to the Incarnon form.
|}
{{CustomCollapsible/End}}
"""

# The trimmed world (`paths`) holds Lex Prime only: its page names no gun outside it.
PRIME_GENESIS_STUB = (
    GENESIS_STUB.replace("! class=unsortable | {{Weapon|Lex}}\n", "")
    .replace('| style="text-align:center" | X = 20%\n', "")
    .replace('| colspan="2" style="text-align:center" | -', '| style="text-align:center" | -')
)

# Family pages in the shape of the saved Kuva/Tenet/Coda_Weapons pages.
PAGE_STUBS = {
    "Incarnon_Evolutions": PRIME_GENESIS_STUB,
    "Laetum": LAETUM_STUB,
    "Kuva_Weapons": _family_page("Kuva Hind"),
    "Tenet_Weapons": _family_page("Tenet Example"),
    "Coda_Weapons": _family_page("Coda Example"),
    "Enemy_Body_Parts": _body_parts_page(),
    "Impact_Damage": _efficacy("Grineer"),
    "Puncture_Damage": _efficacy("Corpus"),
}


DENSE_CROWD = 1 / 8  # enemies per m²: several around a 3 m blast (DENSITY fits one)


@pytest.fixture
def dense_crowd(monkeypatch: pytest.MonkeyPatch) -> float:
    """A crowd denser than `DENSITY`, for tests of what the enemies around a target get."""
    monkeypatch.setattr(domain_crowd, "DENSITY", DENSE_CROWD)
    return DENSE_CROWD


@pytest.fixture
def paths(tmp_path: Path) -> Paths:
    """Fixture raw data + stub wiki pages + the real reference/ files, in a temp project."""
    raw = tmp_path / "cache/raw"
    shutil.copytree(FIXTURE_RAW, raw)
    (raw / "wiki").mkdir()
    reference = tmp_path / "reference"
    shutil.copytree(ROOT / "reference", reference)
    _keep_fixture_guns(raw, reference / "galvanized_behaviour.json")
    _keep_fixture_guns(raw, reference / "headshot.json")
    _keep_fixture_guns(raw, reference / "weapon_tags.json")
    _keep_fixture_guns(raw, reference / "blasts.json")
    _keep_fixture_guns(raw, reference / "fire_overrides.json")
    _keep_rows(reference / "main_attack.json", {"Lex Prime", "Laetum"})
    _keep_rows(reference / "melee_incarnon.json", set())  # no Incarnon melee in the fixtures
    _keep_overrides(raw, reference / "overrides.json", {"ZarimanHeavyPistol", "PrimeLex"})
    _keep_enemies(reference / "enemies.json")
    _keep_auras(raw, reference / "aura_buffs.json")
    for page in wiki_local.pages(reference):
        if page.format == "lua":
            stub = MODULE_STUBS.get(page.stem, "return {}")
        else:
            native = wiki_incarnon.NATIVE_FEED in page.feeds
            stub = PAGE_STUBS.get(page.stem, NATIVE_STUB if native else "stub")
        (raw / "wiki" / page.filename).write_text(stub, encoding="utf-8")
    return Paths(
        raw=raw, reference=reference, gamedata=tmp_path / "gamedata", img=tmp_path / "cache/img"
    )


def _keep_rows(table: Path, names: set[str]) -> None:
    """Rows only for the guns the stub pages give perks."""
    data = json.loads(table.read_text())
    data["weapons"] = {u: r for u, r in data["weapons"].items() if r["name"] in names}
    table.write_text(json.dumps(data))


def _keep_overrides(raw: Path, table: Path, perk_guns: set[str]) -> None:
    """Zoom entries for fixture guns; perk entries only for the guns the stub pages cover; mod
    and arcane entries only for those in the fixture DE files."""
    guns = {
        w["uniqueName"]
        for name in ("Primary.json", "Secondary.json")
        for w in json.loads((raw / "wfcd" / name).read_text())
    }
    upgrades = "".join(
        (raw / "de" / name).read_text()
        for name in ("ExportUpgrades_en.json", "ExportRelicArcane_en.json")
    )
    data = json.loads(table.read_text())

    def keep(key: str) -> bool:
        uid, _, part = key.partition("#")
        if not part:
            return f'"{uid}"' in upgrades
        if part == "zoom":
            return uid in guns
        return uid.rsplit("/", 1)[-1] in perk_guns

    data["entries"] = {k: v for k, v in data["entries"].items() if keep(k)}
    table.write_text(json.dumps(data))


def _keep_enemies(table: Path) -> None:
    """Rows only for the enemies the stub modules hold; the rest are checked against the
    committed gamedata/ by tests/pipeline/test_enemies.py."""
    data = json.loads(table.read_text())
    data["enemies"] = {u: r for u, r in data["enemies"].items() if r["name"] in FIXTURE_ENEMIES}
    table.write_text(json.dumps(data))


def _keep_auras(raw: Path, table: Path) -> None:
    """Rows only for the auras in the fixture game files; the rest are checked against the
    committed gamedata/ by tests/pipeline/test_auras.py."""
    upgrades = json.loads((raw / "de/ExportUpgrades_en.json").read_text())["ExportUpgrades"]
    ids = {u["uniqueName"] for u in upgrades}
    data = json.loads(table.read_text())
    data["auras"] = {u: r for u, r in data["auras"].items() if u in ids}
    table.write_text(json.dumps(data))


def _keep_fixture_guns(raw: Path, table: Path) -> None:
    """The real table names ~70 guns; the fixtures hold a few. Rows for other guns are
    checked against the committed gamedata/ by tests/pipeline/test_direct_bonus.py."""
    guns = {
        w["uniqueName"]
        for name in ("Primary.json", "Secondary.json")
        for w in json.loads((raw / "wfcd" / name).read_text())
    }
    data = json.loads(table.read_text())
    for key in ("weapons", "flat_heads", "separate_extra"):
        if key in data:
            data[key] = {u: row for u, row in data[key].items() if u in guns}
    table.write_text(json.dumps(data))


Built = Callable[[str, int], WeaponBuilds]
ANSWER = Answers(IMG)  # stored /builds answers as `wfb build-all` makes them (G101 R6)


def stub_answer(data: GameData, served: Release, kind: AnswerKind, slug: str) -> bytes:
    """For made-up weapons: only what release validation reads."""
    return json.dumps({"release": served.id, "weapon": {"slug": slug}}).encode()


def running_key(
    dataset: str, budget: int, rivens: bool = False, melee: bool = False
) -> release_writer.Key:
    """A release key of this checkout's code, so the app serves the release."""
    app = versions.APP
    version = versions.calculator_version
    return release_writer.Key(
        dataset,
        "ref",
        version(app),
        budget,
        rivens,
        version(app, versions.MELEE_SEARCH) if melee else "",
        version(app, versions.GUN_ANSWERS),
        version(app, versions.MELEE_ANSWERS),
    )


@pytest.fixture(scope="session")
def built(gamedata: GameData) -> Built:
    """A gun's builds (committed gamedata/) searched once per session: the search is
    deterministic (G16) and the progenitor guns' are the slowest part of the suite."""
    cache: dict[tuple[str, int], WeaponBuilds] = {}

    def get(name: str, budget: int) -> WeaponBuilds:
        if (name, budget) not in cache:
            weapon = next(w for w in gamedata.weapons if w.name == name)
            cache[name, budget] = weapon_builds(gamedata, weapon, budget)
        return cache[name, budget]

    return get


@pytest.fixture(scope="session")
def gamedata() -> GameData:
    """The committed gamedata/ (Q26: domain, optimizer and API tests read it)."""
    return load(ROOT / "gamedata")


@pytest.fixture(scope="session")
def rules(gamedata: GameData) -> StatusRules:
    """Status numbers of the committed gamedata/ (reference/status_rules.json)."""
    return gamedata.status_rules

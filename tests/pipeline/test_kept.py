from app.domain.effects import DamageType
from app.gamedata.builds import Build, ElementRow, SearchedBuild, Variant, WeaponBuilds
from app.gamedata.melee.builds import MeleeBuild, MeleeElementRow, MeleeWeaponBuilds
from app.optimize.build_tasks import Search
from app.optimize.melee.builds import MeleeSearch
from app.pipeline.kept import gun_kept, melee_kept

H, T, C = DamageType.HEAT, DamageType.TOXIN, DamageType.COLD


def _build(name: str, status: str = "best_found") -> Build:
    return Build.model_validate(
        {
            "mods": [name],
            "exilus": None,
            "arcane": None,
            "perks": [],
            "score": 1.0,
            "status": status,
            "search_scope": [],
            "evaluations": 7,
            "forma": None,
            "costs": {},
            "budget_capped": True,
        }
    )


def _loadout(name: str) -> SearchedBuild:
    return SearchedBuild(
        mods=[name], exilus=None, arcane=None, perks=[], status="best_found", evaluations=3
    )


def _variant(e: DamageType, factions: str) -> Variant:
    return Variant(
        element=e,
        max=_build(f"{e}-max"),
        recommended=_build(f"{e}-rec"),
        factions={"Grineer": _build(f"{e}-grineer", factions)},
        denominators={},
        primer=_build(f"{e}-primer"),
        single_target=_build(f"{e}-single"),
    )


def test_each_gun_search_finds_its_stored_build() -> None:
    """Kuva gun: element 2's faction builds are what-ifs (searched never); element 3 only has
    its row's Recommended loadout."""
    rows = [
        ElementRow(element=e, rank=i, searched=1.0, what_if=1.0, optimized=i < 3, recommended=r)
        for i, (e, r) in enumerate([(H, None), (T, None), (C, _loadout("cold-rec"))], 1)
    ]
    stored = WeaponBuilds(
        weapon="w",
        slug="w",
        variants=[_variant(H, "best_found"), _variant(T, "what_if")],
        elements=rows,
    )

    def mods(task: Search) -> list[str] | None:
        found = gun_kept(stored, task)
        return found.mods if found else None

    assert mods(Search("combat", H)) == [f"{H}-rec"]
    assert mods(Search("max", T)) == [f"{T}-max"]
    assert mods(Search("primer", T)) == [f"{T}-primer"]
    assert mods(Search("combat", T, single_target=True)) == [f"{T}-single"]
    assert mods(Search("combat", H, "Grineer")) == [f"{H}-grineer"]
    assert mods(Search("combat", T, "Grineer")) is None  # a what-if
    assert mods(Search("combat", C)) == ["cold-rec"]
    assert mods(Search("max", C)) is None
    kept = gun_kept(stored, Search("max", H))
    assert kept is not None and kept.budget_capped and kept.evaluations == 7


def test_each_melee_search_finds_its_stored_build() -> None:
    def build(element: DamageType, faction: str | None, single: bool = False) -> MeleeBuild:
        return MeleeBuild(
            mode="normal",
            faction=faction,
            element=element,
            mods=[f"{element}-{faction}-{single}"],
            exilus=None,
            arcane=None,
            score=1.0,
            status="best_found",
            evaluations=1,
            forma=None,
            single_target=single,
        )

    stored = MeleeWeaponBuilds(
        weapon="w",
        slug="w",
        polarities_unknown=False,
        builds=[build(H, None), build(H, "Grineer"), build(H, None, True)],
        elements=[
            MeleeElementRow(mode="normal", element=H, rank=1, searched=1.0),
            MeleeElementRow(
                mode="normal", element=T, rank=2, searched=1.0, recommended=_loadout("t")
            ),
        ],
    )

    def mods(task: MeleeSearch) -> list[str] | None:
        found = melee_kept(stored, task)
        return found.mods if found else None

    assert mods(MeleeSearch("normal", H)) == [f"{H}-None-False"]
    assert mods(MeleeSearch("normal", H, "Grineer")) == [f"{H}-Grineer-False"]
    assert mods(MeleeSearch("normal", H, single_target=True)) == [f"{H}-None-True"]
    assert mods(MeleeSearch("normal", T)) == ["t"]
    assert mods(MeleeSearch("normal", T, "Grineer")) is None
    assert mods(MeleeSearch("slam", H)) is None

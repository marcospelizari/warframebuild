"""A gun's stored builds -> the /builds response, each build scored by `build_response`
(PLAN Q28b, option A)."""

from app.answers.build_response import build_response, weapon_ref
from app.answers.schemas.build import CalcRequest
from app.answers.schemas.stored import (
    AuraChoice,
    BuildsResponse,
    ElementChoice,
    NotModelled,
    Primer,
    RivenAdvice,
    RivenTrait,
    StoredBuild,
    VariantBuilds,
)
from app.domain.damage.damage_type import DamageType
from app.domain.mods.rivens import shown
from app.gamedata.builds import Build as Stored
from app.gamedata.builds import PrimerNumbers, RivenScore
from app.gamedata.builds import RivenAdvice as StoredRiven
from app.gamedata.release import Release
from app.gamedata.store import GameData
from app.optimize.fight.candidates import unmodelled
from app.optimize.scoring.frame_build import frame_conditions
from app.optimize.scoring.primer import assumptions
from app.optimize.scoring.single_target import same_picks


def expand(data: GameData, release: Release, slug: str) -> bytes:
    """The stored builds of `slug` with every build scored by `build_response`."""
    stored = release.builds(slug)
    weapon = data.weapon_by_slug[slug]
    aura_names = {a.unique_name: a.name for a in data.auras.auras}

    def scored(
        b: Stored, element: DamageType | None, single: bool = False, frame: bool = False
    ) -> StoredBuild:
        choices = CalcRequest(
            weapon=slug,
            mods=b.mods,
            exilus=b.exilus,
            arcane=b.arcane,
            perks=b.perks,
            bonus_element=element,
            single_target=single,
            frame=frame,
        )
        return StoredBuild(
            status=b.status,
            search_scope=b.search_scope,
            evaluations=b.evaluations,
            score=b.score,
            forma=b.forma,
            without=b.without,
            shards=b.shards,
            auras=None
            if b.auras is None
            else [
                AuraChoice(unique_name=a.aura, name=aura_names[a.aura], score=a.score)
                for a in b.auras
            ],
            build=build_response(data, choices),
        )

    good = slug in release.good_primers
    out = BuildsResponse(
        release=release.id,
        dataset_hash=release.dataset_hash,
        weapon=weapon_ref(weapon),
        elements=[ElementChoice(**r.model_dump(exclude={"recommended"})) for r in stored.elements],
        variants=[
            VariantBuilds(
                element=v.element,
                max=scored(v.max, v.element),
                recommended=scored(v.recommended, v.element),
                factions={f: scored(b, v.element) for f, b in v.factions.items()},
                denominators=v.denominators,
                primer=_primer(scored(v.primer, v.element), v.primer_numbers)
                if good and v.primer and v.primer_numbers
                else None,  # the Primer tab is shown for good primers only
                riven=_riven(data, v.riven) if v.riven else None,
                single_target=scored(v.single_target, v.element, single=True)
                if v.single_target
                else None,
                single_target_same=v.single_target is not None
                and _same(v.single_target, v.recommended),
                single_target_riven=_riven(data, v.single_target_riven)
                if v.single_target_riven
                else None,
                frame=scored(v.frame, v.element, frame=True) if v.frame else None,
                frame_same=v.frame is not None and _same(v.frame, v.recommended),
                frame_needs=frame_conditions(data, weapon, v.frame.perks) if v.frame else [],
            )
            for v in stored.variants
        ],
        good_primer=good,
        not_modelled=[
            NotModelled(
                kind=u.kind,
                name=u.name,
                support=u.effects.support,
                text=[*u.effects.unparsed, *([u.effects.note] if u.effects.note else [])],
            )
            for u in unmodelled(data, weapon)
        ],
    )
    return out.model_dump_json().encode()


def _same(a: Stored, b: Stored) -> bool:
    return same_picks(a, b) and sorted(a.perks) == sorted(b.perks)


def _primer(build: StoredBuild, n: PrimerNumbers) -> Primer:
    return Primer(build=build, **n.model_dump(), assumptions=assumptions())


def _riven(data: GameData, r: StoredRiven) -> RivenAdvice:
    names = {m.unique_name: m.name for m in data.mods.mods}
    return RivenAdvice(
        riven_type=r.riven_type,
        replaces=names.get(r.replaces, r.replaces) if r.replaces else None,
        slot_free=r.slot_free,
        positives=[_trait(x) for x in r.positives],
        negatives=[_trait(x) for x in r.negatives],
    )


def _trait(x: RivenScore) -> RivenTrait:
    r = x.roll
    return RivenTrait(
        tag=r.tag,
        name=r.name,
        text=shown(r.name, r.shown_as, r.value),
        value=r.value,
        score=x.score,
    )

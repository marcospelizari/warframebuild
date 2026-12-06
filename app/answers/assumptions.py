"""The `assumptions[]` of a /calc build: what the numbers take for granted, with sources."""

from collections.abc import Sequence

from app.answers.schemas.build import Assumption, Combat, Source
from app.domain.damage.damage_type import DamageType
from app.domain.enemies.crowd import CLOUD_DENSITY, DENSITY, MAX_PRIMED
from app.domain.mods.effects import Support
from app.domain.status.rules import StatusRules
from app.domain.weapons.class_mechanics import BEAM_DECAY_DELAY_S, BEAM_DECAY_S, BEAM_RAMP_S
from app.domain.weapons.fire_rate import CLICK_RATE
from app.domain.weapons.forms import INCARNON, NORMAL
from app.gamedata.enemies import Enemy
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Effects, Perk, Weapon
from app.optimize.fight.conditions import Resolved
from app.optimize.fight.evaluate import Evaluation

MAIN_ATTACK = {
    NORMAL: "Charge and burst from the first listed attack",
    INCARNON: "Incarnon Form; magazine and reload of the normal form (no charge count known)",
}
# Saved Incarnon:184 own ammunition, magazine refilled at the end, :1113 not magazine mods;
# Laetum:42 reverts when spent; Multishot:6 no extra ammo per projectile.
CHARGES = (
    "Incarnon Form; its own charges are the magazine ({:g}, magazine mods do not change them), "
    "one per ammo cost of a shot, multishot free; no reload; {}; once they are spent the gun "
    "reverts at once to its normal form, with a full magazine, the perks of that form and the "
    "procs already on the target{}"
)
FULL_START = ("each fight starts with full charges", "")
# Saved <gun>_Incarnon_Genesis: fill count; Strun_Incarnon_Genesis:19, :75 the transmute.
GAUGE_START = (
    "each fight starts in the normal form, whose shots fill the gauge ({} {} hits{}, every "
    "one landing), then it transmutes (an animation of the normal form's reload)",
    ", then fills the gauge again",
)


def _charges(e: Evaluation) -> str:
    g = e.gauge
    if g is None:
        return CHARGES.format(e.magazine, *FULL_START)
    pellets = ", a pellet each" if g.per_pellet else ""
    start, back = GAUGE_START[0].format(g.hits, g.kind, pellets), GAUGE_START[1]
    return CHARGES.format(e.magazine, start, back)


def assumptions(
    weapon: Weapon,
    e: Evaluation,
    fights: Combat,
    conditions: Resolved,
    enemies: Sequence[Enemy],
    crowd: StatusRules | None = None,
) -> list[Assumption]:
    """`enemies`: the representative enemies, whose `bane` says which faction mods hit them;
    `crowd`: the status rules when the combat score counts area damage around each target."""
    hit = ", ".join(sorted({x.faction for x in enemies if x.bane is not None}))
    unhit = ", ".join(sorted({x.faction for x in enemies if x.bane is None}))
    out = [
        Assumption(id="max_rank", text="Mods at max rank"),
        Assumption(
            id="unconditional",
            text="Arsenal and DPS figures: only unconditional mod effects (as in the arsenal)",
        ),
        Assumption(
            id="conditions",
            text=(
                "Combat counts conditional effects as mid-mission: kill stacks at max; buffs "
                "from hits, crits, status procs and reloads at the stacks the build's own "
                "trigger rate holds (a stack is lost when the buff times out), rates taken "
                "before those buffs; first-shot bonuses by their share of the magazine; "
                "Galvanized bonuses per status type on the target (not Knockdown or Lifted)"
            ),
            source=Source.wiki("Galvanized_Aptitude"),
        ),
        Assumption(
            id="main_attack",
            text=_charges(e) if e.charges else MAIN_ATTACK[e.form],
            source=source("Incarnon") if e.charges else None,
        ),
        Assumption(id="direct_only", text="DPS figures: direct hits on the body; no DoT or Blast"),
        Assumption(
            id="combat",
            text=(
                f"Combat: representative Steel Path enemies at level {fights.level}, expected "
                f"values (average crits and procs), {fights.cap_s:g} s cap; DoT, Blast, armor "
                "strip, Viral, Magnetic, Puncture and Cold count; Cold freeze, Magnetic "
                "shield-break burst, Sentient adaptation and Overguard not modelled"
            ),
            value=fights.level,
            source=Source.wiki("Enemy_Level_Scaling"),
        ),
        Assumption(
            id="combat_simplified",
            text=(
                "Combat simplifications: all parts of a shot land with it; Electricity and Gas "
                "procs tick with their own +1; Heat keeps burning while procs come faster than "
                "its duration; the sniper combo never decays (no misses, reload gaps ignored); "
                f"beams ramp from their start value to full over {BEAM_RAMP_S:g} s and decay "
                f"{BEAM_DECAY_DELAY_S:g} s after a stop over {BEAM_DECAY_S:g} s (linear)"
            ),
        ),
        Assumption(
            id="bane",
            text=f"Faction damage mods hit {hit} enemies; none for {unhit} (not listed)",
            source=Source.wiki("Faction_Damage_Mods"),
        ),
        Assumption(
            id="armor",
            text=(
                "Armor per the wiki formula; a Simulacrum check at level 1 saw less armor "
                "than it predicts (open)"
            ),
            source=Source.wiki("Armor"),
        ),
    ]
    if e.headshot:
        text = (
            f"Aimed at heads ({e.headshot.reason}): head DPS while aiming, at the highest zoom, "
            "on the reference head; body DPS is hip-fire"
        )
        out.append(Assumption(id="headshot", text=text, source=source(e.headshot.source)))
        if e.head_triggered:
            text = (
                "Needs headshots, shown at 0 and max hit stacks (kill stacks not counted): "
                + ", ".join(e.head_triggered)
            )
            out.append(Assumption(id="head_stacks", text=text))
    c = conditions
    if c.needs_kills:
        text = "Needs kills, at max stacks in combat: " + ", ".join(c.needs_kills)
        out.append(Assumption(id="needs_kills", text=text))
    if c.needs_casts:
        text = (
            "Needs ability casts, at max stacks in combat (a cast at least once per buff "
            "duration): " + ", ".join(c.needs_casts)
        )
        out.append(Assumption(id="needs_casts", text=text))
    if c.held:
        text = "Conditional buffs in combat (stacks held, or share of shots or time): " + ", ".join(
            f"{name} {stacks:.3g}/{top}" for name, stacks, top in c.held
        )
        out.append(Assumption(id="held_stacks", text=text))
    if c.inactive:
        text = "Never active in combat (needs melee kills or headshots): "
        out.append(Assumption(id="inactive_conditions", text=text + ", ".join(c.inactive)))
    out += not_counted(e.not_modelled)
    if e.aoe_parts:
        out.append(
            Assumption(id="aoe_full", text="AoE parts at full damage on the target, no falloff")
        )
    if crowd:
        out.append(
            Assumption(
                id="crowd",
                text=(
                    f"Combat over a crowd: 1 enemy per {1 / DENSITY:g} m² around each target, at "
                    f"most {MAX_PRIMED:g} per area, take AoE parts (linear falloff), Gas and "
                    f"Electricity ticks ({crowd.area_ticks[DamageType.GAS]:g} m) and Blast "
                    f"detonations ({crowd.blast.radius_m:g} m); an enemy around with Blast "
                    "stacks detonates too, on the target and its neighbours, at the cap and on "
                    "death; a detonation deals damage only, it adds no Blast stacks; the cost "
                    "is the time per kill over target and crowd"
                ),
                value=DENSITY,
                source=Source.wiki("Gas_Damage"),
            )
        )
        if any(a.cloud for a in weapon.attacks):
            out.append(
                Assumption(
                    id="cloud_crowd",
                    text=(
                        f"Within the lingering cloud: 1 enemy per {1 / CLOUD_DENSITY:g} m² (the "
                        "clump stands in it; fitted to in-game kill times)"
                    ),
                    value=CLOUD_DENSITY,
                )
            )
    if e.note:
        out.append(Assumption(id="incarnon_note", text=e.note))
    if e.inactive_perks:
        text = f"No effect in {e.form} form: " + ", ".join(e.inactive_perks)
        out.append(Assumption(id="inactive_perks", text=text))
    if e.sets:
        text = "Mod set bonuses count only the set mods on this gun: " + ", ".join(e.sets)
        out.append(Assumption(id="set_pieces", text=text))
    if e.firing.clicked and (e.fire_rate_stat or 0) > CLICK_RATE:
        text = f"Semi-auto fired at most {CLICK_RATE:g} shots/s (a player's click rate)"
        out.append(Assumption(id="click_rate", text=text, value=CLICK_RATE))
    if e.firing.spool:
        floor, shots = e.firing.spool
        text = (
            f"Fire rate falls to {floor:.0%} over {shots} shots with the trigger held; "
            "the mean over its charges is used"
        )
        out.append(Assumption(id="spool_down", text=text, value=floor))
    if e.ammo_cost_assumed:
        out.append(Assumption(id="ammo_cost", text="1 ammo per shot", value=1))
    if e.bonus_element and weapon.bonus_element:
        out.append(
            Assumption(
                id="bonus_element_share",
                text="Bonus element at its maximum share of base damage",
                value=e.bonus_element[1],
                source=Source.wiki(weapon.bonus_element.page),
            )
        )
    return out


def not_counted(entries: Sequence[tuple[str, Effects]]) -> list[Assumption]:
    """Build entries partly or not modelled: their parsed effects count, the listed text does
    not (R6, G102)."""
    shown = [
        f"{name}: {', '.join(t.rstrip('.') for t in e.unparsed) or 'its effect'}"
        for name, e in entries
        if e.support != Support.FULL
    ]
    if not shown:
        return []
    text = "Not counted (the rest of these entries counts): " + "; ".join(shown)
    return [Assumption(id="not_modelled", text=text)]


def source(title: str | None) -> Source | None:
    return Source.wiki(title) if title else None


def incarnon_melee(weapon: MeleeWeapon, perks: Sequence[Perk]) -> list[Assumption]:
    """A melee build in Incarnon Form (PLAN G99 Q3, Q6; entry: Incarnon:186): its steady
    state and the perk conditions counted as met."""
    ev = weapon.evolutions
    if ev is None:
        return []
    text = (
        "Always in Incarnon Form, as mid-mission: entering it (combo, then a heavy attack) "
        "is not counted. Counted: the form's own stats and the chosen evolutions"
    )
    out = [Assumption(id="incarnon_form", text=text, source=source("Incarnon"))]
    out.append(Assumption(id="incarnon_mechanic", text=ev.mechanic.text))
    if ev.mechanic.note:
        out.append(Assumption(id="incarnon_mechanic_note", text=ev.mechanic.note))
    met = [f"{p.name} ({', '.join(ev.met[p.name])})" for p in perks if p.name in ev.met]
    if met:
        text = "Evolution conditions counted as met: " + ", ".join(met)
        out.append(Assumption(id="incarnon_met", text=text))
    return out

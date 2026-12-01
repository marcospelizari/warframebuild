import type { MeleeBuild } from "@/api/client";
import { trim } from "@/lib/format";
import { Capacity, ProgenitorBonus, Row } from "./ArsenalParts";
import { arsenalOrder, DamageName } from "./StatsPanel";
import s from "./StatsPanel.module.css";

const EVO = ["", "", "II", "III", "IV", "V"]; // game names of the Incarnon tiers

/** The melee build's numbers: capacity and what the melee score is made of (G98). */
export function MeleeStats({ build }: { build: MeleeBuild }) {
  const { crowd, arsenal: a } = build;
  return (
    <aside aria-label="Calculated numbers of this build" className={s.panel}>
      {build.bonus_element && <ProgenitorBonus bonus={build.bonus_element} />}
      <Capacity forma={build.forma} />
      <div className={s.ars}>
        {build.perks.length > 0 && (
          <>
            <h3>INCARNON EVOLUTIONS</h3>
            <ul className={s.perk}>
              {build.perks.map((p) => (
                <li key={p.name} className={s.ar}>
                  <span className={s.evo}>EVO {EVO[p.tier]}</span>
                  {p.name}
                </li>
              ))}
            </ul>
          </>
        )}
        {a.form && <h3>INCARNON FORM</h3>}
        <dl>
          <Row k="Attack Speed" v={trim(a.attack_speed, 2)} />
          <Row k="Range" v={`${trim(a.range, 1)}m`} />
        </dl>
        <h3>DAMAGE</h3>
        <dl>
          <Row k="Critical Chance" v={`${trim(a.critical_chance * 100, 1)}%`} />
          <Row k="Critical Damage" v={`${trim(a.critical_multiplier, 1)}x`} />
          <Row k="Status" v={`${trim(a.status_chance * 100, 1)}%`} />
          {arsenalOrder(a.damage).map(([type, value]) => (
            <Row key={type} k={<DamageName type={type} parts={a.combined[type]} />} v={trim(value, 1)} />
          ))}
          <Row k="Total" v={trim(a.total_damage, 1)} total />
        </dl>
        <h3>CALCULATED</h3>
        <dl>
          <Row k="Kill time per enemy hit" v={`${trim(build.kill_time, 2)}s`} />
          <Row k="One target, average kill" v={`${trim(build.combat.score, 2)}s`} />
          <Row k="Enemies hit per attack" v={trim(crowd.enemies, 1)} />
          {crowd.reach != null && <Row k="Swing reach" v={`${trim(crowd.reach, 1)}m`} />}
          {crowd.radius != null && <Row k="Radius" v={`${trim(crowd.radius, 1)}m`} />}
          {build.mode === "normal" ? (
            <>
              <Row k="Damage over them" v={`${trim(crowd.share, 2)}x`} />
              {crowd.reached > 0 && (
                <Row k="Enemies reached by Melee Influence" v={trim(crowd.reached, 1)} />
              )}
              <Row k="Combo counter" v={`${trim(build.combo, 1)}x`} />
            </>
          ) : (
            <Row k="Heavy attack combo" v={`${trim(build.combo, 2)}x`} />
          )}
        </dl>
      </div>
      <p className={s.note}>
        Arsenal numbers of the normal attack at 1x combo, mods at max rank; kill times count
        the combo the build reaches.
      </p>
    </aside>
  );
}

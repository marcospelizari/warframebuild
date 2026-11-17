import type { ReactNode } from "react";
import type { BonusElement, DamageType, Forma } from "@/api/client";
import { damageIcon } from "./art";
import s from "./StatsPanel.module.css";

/** Pieces of the arsenal stat screen shared by the gun and melee panels. */

export const cap = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export function Icon({ type, className, alt = "" }: { type: DamageType; className?: string; alt?: string }) {
  const src = damageIcon(type);
  return src ? <img className={className} src={src} alt={alt} /> : null;
}

export function Row({ k, v, total = false }: { k: ReactNode; v: string; total?: boolean }) {
  return (
    <div className={total ? `${s.ar} ${s.tot}` : s.ar}>
      <dt>{k}</dt>
      <dd>{v}</dd>
    </div>
  );
}

export function ProgenitorBonus({ bonus }: { bonus: BonusElement }) {
  return (
    <>
      <div className={s.pgb}>
        <Icon type={bonus.damage_type} className={s.di} />
        <strong>
          +{Math.round(bonus.share * 100)}% {cap(bonus.damage_type)}
        </strong>
        <span>Progenitor bonus</span>
      </div>
      <p className={s.note}>Every stat and kill time on this page includes this bonus.</p>
    </>
  );
}

/** Mod capacity used by the build's forma layout. */
export function Capacity({ forma, pending = false }: { forma: Forma | null; pending?: boolean }) {
  const usedPct = pending ? 0 : forma ? Math.min(100, (forma.used / forma.capacity) * 100) : 100;
  return (
    <>
      <div className={s.cap}>
        <span>CAPACITY</span>
        <span>{pending ? "…" : forma ? `${forma.used}/${forma.capacity}` : "Does not fit"}</span>
      </div>
      <div className={s.bar} aria-hidden="true">
        <div style={{ width: `${usedPct}%`, background: forma ? undefined : "#e0735f" }} />
      </div>
    </>
  );
}

import type { MeleeMode } from "@/api/client";
import s from "./ScoreStrip.module.css";

type Props = { mode: MeleeMode; incarnon: boolean; polaritiesUnknown: boolean };

/** What the melee calculation leaves out or assumes (G96, G98). */
export function MeleeNotes({ mode, incarnon, polaritiesUnknown }: Props) {
  return (
    <section aria-labelledby="mn" className="mt-8">
      <h2 id="mn" className="m-0 mb-2 font-display text-xl font-normal">
        How melee is calculated
      </h2>
      <ul className={s.notes}>
        <li>Stance multipliers are not counted: plain hits at the weapon's attack speed.</li>
        <li>Combo counter at 12×: effects that grow with combo count at that.</li>
        {mode === "slam" && (
          <li>
            Slam: a small jump and heavy slam, one per second, landing at the build's Initial
            Combo, which the slam spends.
          </li>
        )}
        {mode === "throw" && (
          <li>
            Glaive throw: throw the glaive, then detonate it in flight with a heavy attack. The
            throw hits the target; the explosion hits every enemy in its radius and spends the
            combo. Range mods do not widen it.
          </li>
        )}
        {incarnon && <li>Incarnon form not calculated: these builds use the normal form.</li>}
        {polaritiesUnknown && (
          <li>Built-in slot polarities are unknown for this weapon: forma counts assume none.</li>
        )}
      </ul>
    </section>
  );
}

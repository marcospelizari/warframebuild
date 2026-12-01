import type { MeleeBuild } from "@/api/client";
import { trim } from "@/lib/format";
import { crowdText } from "@/lib/melee";
import { KillList } from "./ScoreStrip";
import s from "./ScoreStrip.module.css";

/** Kill time per enemy hit (the score the melee build was chosen by), opening to the
    single-target kill of each enemy. */
export function MeleeScore({ build }: { build: MeleeBuild }) {
  const { combat } = build;
  return (
    <details className={s.score}>
      <summary>
        <span className="font-display text-[42px] leading-none text-gold">
          {trim(build.kill_time, 2)} s
        </span>
        <span className="flex-[1_1_360px] text-[15px] leading-normal text-soft">
          Kill time per enemy hit: the average kill of one level {combat.level} Steel Path enemy
          ({trim(combat.score, 2)} s, {combat.enemies.length} enemies, within {combat.cap_s} s),
          shared over {crowdText(build)}.
        </span>
        <span className={`${s.more} text-[15px] text-cyan`} />
      </summary>
      <div className="px-1 pt-0.5 pb-5">
        <KillList enemies={combat.enemies} capS={combat.cap_s} factions={!build.faction} />
      </div>
    </details>
  );
}

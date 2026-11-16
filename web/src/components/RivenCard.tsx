import type { BuildsResponse } from "@/api/client";
import s from "./BesideBuild.module.css";
import u from "./ui.module.css";

type Advice = NonNullable<BuildsResponse["variants"][number]["riven"]>;

const SHOWN = { positives: 6, negatives: 4 };

type Props = {
  advice: Advice;
  pct: (gained: number, base: number) => string;
};

/** G95: the riven traits to look for beside the Recommended build, best first. */
export function RivenCard({ advice, pct }: Props) {
  const positives = advice.positives.slice(0, SHOWN.positives);
  const negatives = advice.negatives.slice(0, SHOWN.negatives);
  const best = positives[0];

  return (
    <div className={s.card}>
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h3 className="m-0 font-display text-xl font-normal">Riven</h3>
        <span className={u.tag}>{advice.riven_type} riven</span>
      </div>
      <p className={s.note}>
        Traits to look for, best first: what each adds on an average riven
        {advice.replaces
          ? ` in place of ${advice.replaces}`
          : " in the empty slot"}
        .
      </p>
      <ol className={s.rows} aria-label="Traits to look for">
        {positives.map((t) => (
          <li key={t.tag} className={s.row}>
            <span className="flex-1 text-cream">{t.name}</span>
            <span className="text-cyan">
              {pct(t.score - advice.slot_free, advice.slot_free)}
            </span>
          </li>
        ))}
      </ol>
      <p className={s.note}>
        Where:{" "}
        {advice.replaces
          ? `in place of ${advice.replaces}, the mod that costs least`
          : "in the empty slot"}
        . Slot order matters only for elements: a riven with Heat, Cold, Toxin
        or Electricity combines in slot order like an element mod, so put it
        where the build's combined elements stay the same. Other traits work in
        any slot.
      </p>
      {best && negatives.length > 0 && (
        <>
          <h4 className="mt-4 mb-0 text-[15px] font-semibold text-label">
            Negatives that hurt least
          </h4>
          <ol className={s.rows} aria-label="Negatives that hurt least">
            {negatives.map((t) => (
              <li key={t.tag} className={s.row}>
                <span className="flex-1 text-cream">−{t.name}</span>
                <span className="text-muted">{loss(t.score, best.score)}</span>
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  );
}

/** A negative beside the best trait: what it costs, or nothing. */
function loss(score: number, best: number): string {
  const share = (1 - score / best) * 100;
  return share < 0.05 ? "no loss" : `−${share.toFixed(1)}%`;
}

import { Link } from "@tanstack/react-router";
import { FRAME, factionSlug, PRIMER, SINGLE_TARGET } from "@/lib/faction";
import u from "./ui.module.css";

type Props = {
  slug: string;
  factions: string[];
  faction: string | null; // a faction name, PRIMER, SINGLE_TARGET, FRAME, or null = Recommended
  level: number;
  primer: boolean; // the gun has a Primer build
  // G100: "tab" when the Single-target build differs from Recommended, "same" when
  // Recommended is also the Single-target build, null when there is none.
  single?: "tab" | "same" | null;
  frame?: string[]; // G118: the conditions the frame build needs; empty = no frame tab
  mode?: string; // melee: the mode tab, kept across build links
};

/** Recommended / Single-target / With frame condition / Faction builds / Primer as links:
 * every build has its own URL (G88). */
export function BuildTabs(props: Props) {
  const { slug, factions, faction, level, primer, single = null, frame = [], mode } = props;
  const search = mode ? { mode } : undefined;
  const first = factions[0];
  const isPrimer = faction === PRIMER;
  const isSingle = faction === SINGLE_TARGET;
  const isFrame = faction === FRAME;
  const isFaction = faction !== null && !isPrimer && !isSingle && !isFrame;
  const note = isPrimer
    ? "Fire it for a moment to spread statuses, then switch to your main weapon: its hits do more damage on the primed enemies."
    : isFrame
      ? `Needs ${frame.join(", ")}.`
      : isSingle
      ? "For boss fights, where nothing dies: Galvanized mods get no kill stacks. Other kill bonuses and the enemies hit at once count as in Recommended."
      : faction === null
        ? `One build to keep equipped: the fastest ${mode ? "kill per enemy hit" : "average kill"} against level ${level} Steel Path enemies of all ${factions.length} factions.${single === "same" ? " Also the best Single-target build, for bosses where Galvanized mods get no kill stacks." : ""}`
        : `The fastest kills against level ${level} Steel Path ${faction} enemies. Swap to it for missions against that faction.`;
  return (
    <>
      <nav
        aria-label="Build type"
        className="mt-[22px] flex flex-wrap justify-center border-y border-line"
      >
        <Link
          resetScroll={false}
          className={u.tab}
          to="/w/$slug"
          params={{ slug }}
          search={search}
          activeOptions={{ exact: true }}
          aria-current={faction === null ? "page" : undefined}
        >
          Recommended
        </Link>
        {(single === "tab" || isSingle) && (
          <Link
            resetScroll={false}
            className={u.tab}
            to="/w/$slug/$faction"
            params={{ slug, faction: SINGLE_TARGET }}
            search={search}
            aria-current={isSingle ? "page" : undefined}
          >
            Single-target
          </Link>
        )}
        {(frame.length > 0 || isFrame) && (
          <Link
            resetScroll={false}
            className={u.tab}
            to="/w/$slug/$faction"
            params={{ slug, faction: FRAME }}
            search={search}
            aria-current={isFrame ? "page" : undefined}
          >
            With frame condition
          </Link>
        )}
        {first && (
          <Link
            resetScroll={false}
            className={u.tab}
            to="/w/$slug/$faction"
            params={{ slug, faction: factionSlug(isFaction ? faction : first) }}
            search={search}
            aria-current={isFaction ? "page" : undefined}
          >
            Faction builds
          </Link>
        )}
        {primer && (
          <Link
            resetScroll={false}
            className={u.tab}
            to="/w/$slug/$faction"
            params={{ slug, faction: PRIMER }}
            aria-current={isPrimer ? "page" : undefined}
          >
            Primer
          </Link>
        )}
      </nav>
      <p className="mx-auto mt-3 mb-0 max-w-[72ch] text-center text-[15px] leading-normal text-soft">
        {note}
      </p>
      {isFaction && (
        <nav aria-label="Faction" className="mt-3 flex flex-wrap justify-center gap-1.5">
          {factions.map((f) => (
            <Link
              resetScroll={false}
              key={f}
              className={`${u.chip} inline-flex items-center no-underline`}
              to="/w/$slug/$faction"
              params={{ slug, faction: factionSlug(f) }}
              search={search}
              aria-current={f === faction ? "page" : undefined}
            >
              {f}
            </Link>
          ))}
        </nav>
      )}
    </>
  );
}

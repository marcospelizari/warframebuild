import { Link } from "@tanstack/react-router";
import type { MeleeMode } from "@/api/client";
import { MODE_LABEL } from "@/lib/melee";
import u from "./ui.module.css";

type Props = {
  slug: string;
  faction: string | null; // URL segment of the faction or Single-target build shown, or null
  modes: MeleeMode[];
  mode: MeleeMode;
};

/** Melee attack modes as links (?mode=), so each build keeps its own URL (G98). */
export function ModeTabs({ slug, faction, modes, mode }: Props) {
  return (
    <nav aria-label="Attack" className="mt-5 flex flex-wrap justify-center gap-1.5">
      {modes.map((m) =>
        faction ? (
          <Link
            key={m}
            resetScroll={false}
            className={`${u.chip} inline-flex items-center no-underline`}
            to="/w/$slug/$faction"
            params={{ slug, faction }}
            search={{ mode: m }}
            aria-current={m === mode ? "page" : undefined}
          >
            {MODE_LABEL[m]}
          </Link>
        ) : (
          <Link
            key={m}
            resetScroll={false}
            className={`${u.chip} inline-flex items-center no-underline`}
            to="/w/$slug"
            params={{ slug }}
            search={{ mode: m }}
            activeOptions={{ exact: true, includeSearch: true }}
            aria-current={m === mode ? "page" : undefined}
          >
            {MODE_LABEL[m]}
          </Link>
        ),
      )}
    </nav>
  );
}

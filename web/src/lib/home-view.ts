import type { Category } from "@/api/client";
import { NO_FILTERS } from "./gun-filter";

/** What the home page shows below the search, kept in its URL so Back returns to it. */
export type HomeView = {
  kind: "guns" | "melee";
  slot: Category; // gun tab
  filters: typeof NO_FILTERS;
  all: boolean; // "Show all" pressed
};

/** The home URL query: only values that differ from the default view. */
export type HomeSearch = {
  kind?: "melee";
  slot?: "secondary";
  type?: string;
  incarnon?: true;
  progenitor?: true;
  all?: true;
};

const flag = (on: unknown) => on === true || on === "true";

/** Reads the query; anything unknown is dropped. */
export function readHome(raw: Record<string, unknown>): HomeSearch {
  return {
    ...(raw.kind === "melee" ? { kind: "melee" as const } : {}),
    ...(raw.slot === "secondary" ? { slot: "secondary" as const } : {}),
    ...(typeof raw.type === "string" && raw.type !== "all" ? { type: raw.type } : {}),
    ...(flag(raw.incarnon) ? { incarnon: true as const } : {}),
    ...(flag(raw.progenitor) ? { progenitor: true as const } : {}),
    ...(flag(raw.all) ? { all: true as const } : {}),
  };
}

export function toView(search: HomeSearch): HomeView {
  return {
    kind: search.kind ?? "guns",
    slot: search.slot ?? "primary",
    filters: {
      type: search.type ?? NO_FILTERS.type,
      incarnon: !!search.incarnon,
      progenitor: !!search.progenitor,
    },
    all: !!search.all,
  };
}

export function toSearch(view: HomeView): HomeSearch {
  const { kind, slot, filters, all } = view;
  return readHome({ kind, slot, ...filters, all });
}

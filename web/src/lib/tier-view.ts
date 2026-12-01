import type { TierBuild } from "@/api/client";

/** The tier list URL query: only values that differ from the default view (Recommended,
 * every type). */
export type TierSearch = { build?: TierBuild; type?: string };

export function readTiers(raw: Record<string, unknown>): TierSearch {
  return {
    ...(raw.build === "single_target" ? { build: "single_target" as const } : {}),
    ...(typeof raw.type === "string" ? { type: raw.type } : {}),
  };
}

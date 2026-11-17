import type { MeleeBuild, MeleeMode, MeleeModeBuilds } from "@/api/client";

export const MODE_LABEL: Record<MeleeMode, string> = {
  normal: "Normal",
  slam: "Slam",
  throw: "Throw",
};

/** The mode whose Recommended build kills fastest (ties: the first tab), as the tier list. */
export function bestMode(modes: MeleeModeBuilds[]): MeleeModeBuilds | undefined {
  return modes.reduce<MeleeModeBuilds | undefined>(
    (best, m) => (!best || m.recommended.score > best.recommended.score ? m : best),
    undefined,
  );
}

/** What one attack reaches, for the kill-time sentence. */
export function crowdText(build: MeleeBuild): string {
  const { enemies, reach, radius } = build.crowd;
  const n = enemies >= 1.05 ? `about ${enemies.toFixed(1)} enemies` : "one enemy";
  if (build.mode === "normal")
    return `${n} a swing reaches (${reach?.toFixed(1)} m, follow-through counted)`;
  const what = build.mode === "slam" ? "the heavy slam's" : "the glaive explosion's";
  return `${n} in ${what} ${radius?.toFixed(1)} m circle`;
}

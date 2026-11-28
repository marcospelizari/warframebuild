/** URL segment of the Primer build: /w/<slug>/primer (no faction has this name). */
export const PRIMER = "primer";

/** URL segment of a faction name; the server uses the same rule (app/api/pages.py). */
export function factionSlug(name: string): string {
  return name.toLowerCase().replace(/ /g, "-");
}

/** URL segment of the Single-target build (G100): /w/<slug>/single-target. */
export const SINGLE_TARGET = "single-target";

/** URL segment of the frame build (G118): /w/<slug>/frame. */
export const FRAME = "frame";

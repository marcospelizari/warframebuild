import type { Category, ExcludedWeapon, MeleeItem, WeaponItem } from "@/api/client";

export type Filters = { tab: Category; type: string; incarnon: boolean; progenitor: boolean };

export const NO_FILTERS = { type: "all", incarnon: false, progenitor: false };

/** What the type and kind filters read: a gun or a melee weapon (its class as the type). */
export type Browsable = Pick<WeaponItem, "weapon_type" | "incarnon" | "progenitor">;

/** The type chips of a list, sorted by name. */
export function typesOf(weapons: Browsable[]): string[] {
  return [...new Set(weapons.map((w) => w.weapon_type))].sort();
}

/** The type chips of one tab, sorted by name. */
export function typesIn(weapons: WeaponItem[], tab: Category): string[] {
  return typesOf(weapons.filter((w) => w.category === tab));
}

export function kept<T extends Browsable>(weapons: T[], f: typeof NO_FILTERS): T[] {
  return weapons.filter(
    (w) =>
      (f.type === "all" || w.weapon_type === f.type) &&
      (!f.incarnon || w.incarnon) &&
      (!f.progenitor || w.progenitor),
  );
}

export function browse(weapons: WeaponItem[], f: Filters): WeaponItem[] {
  return kept(
    weapons.filter((w) => w.category === f.tab),
    f,
  );
}

export type Suggestion =
  | { kind: "gun"; weapon: WeaponItem }
  | { kind: "melee"; weapon: MeleeItem }
  | { kind: "excluded"; weapon: ExcludedWeapon };

/** Name search over guns and melee: names starting with the text first, then other
 * matches, both by name. */
export function suggest(
  weapons: WeaponItem[],
  excluded: ExcludedWeapon[],
  text: string,
  melee: MeleeItem[] = [],
  limit = 7,
): Suggestion[] {
  const q = text.trim().toLocaleLowerCase();
  if (!q) return [];
  const all: Suggestion[] = [
    ...weapons.map((weapon) => ({ kind: "gun" as const, weapon })),
    ...melee.map((weapon) => ({ kind: "melee" as const, weapon })),
    ...excluded.map((weapon) => ({ kind: "excluded" as const, weapon })),
  ];
  const name = (x: Suggestion) => x.weapon.name.toLocaleLowerCase();
  const starts = (x: Suggestion) => (name(x).startsWith(q) ? 0 : 1);
  return all
    .filter((x) => name(x).includes(q))
    .sort((a, b) => starts(a) - starts(b) || a.weapon.name.localeCompare(b.weapon.name))
    .slice(0, limit);
}

/** "Kuva, Tenet or Coda" wins over "Incarnon" when a weapon is both. */
export function tagOf(w: Pick<WeaponItem, "incarnon" | "progenitor">): string | null {
  if (w.progenitor) return "Kuva, Tenet or Coda";
  return w.incarnon ? "Incarnon" : null;
}

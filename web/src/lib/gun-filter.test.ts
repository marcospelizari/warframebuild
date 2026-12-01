import { expect, test } from "vitest";
import { meleeList, weaponList } from "@/test/fixtures";
import { browse, kept, NO_FILTERS, suggest, tagOf, typesIn, typesOf } from "./gun-filter";

const { weapons, excluded } = weaponList;
const names = (xs: { weapon: { name: string } }[]) => xs.map((x) => x.weapon.name);

test("names that start with the text come first", () => {
  expect(names(suggest(weapons, excluded, "  soma "))).toEqual(["Soma", "Soma Prime", "Kuva Soma"]);
  expect(suggest(weapons, excluded, "   ")).toEqual([]);
});

test("guns we do not build are found too, marked excluded", () => {
  expect(suggest(weapons, excluded, "siro")).toEqual([{ kind: "excluded", weapon: excluded[0] }]);
});

test("filters combine within one tab", () => {
  const f = { tab: "primary" as const, ...NO_FILTERS };
  expect(browse(weapons, f)).toHaveLength(35);
  expect(names(browse(weapons, { ...f, type: "Shotgun" }).map((weapon) => ({ weapon })))).toEqual(["Tigris Prime"]);
  expect(browse(weapons, { ...f, incarnon: true, progenitor: true })).toEqual([]);
  expect(typesIn(weapons, "primary")).toEqual(["Rifle", "Shotgun"]);
});

test("progenitor tag wins over incarnon", () => {
  const [soma] = weapons;
  expect(tagOf(soma!)).toBe("Incarnon");
  expect(tagOf({ ...soma!, progenitor: true })).toBe("Kuva, Tenet or Coda");
});

test("melee is found by name and filtered by class", () => {
  const found = suggest(weapons, excluded, "glaive", meleeList.weapons);
  expect(found).toEqual([{ kind: "melee", weapon: meleeList.weapons[2] }]);
  expect(typesOf(meleeList.weapons)).toEqual(["Glaive", "Heavy Blade", "Sword"]);
  expect(kept(meleeList.weapons, { ...NO_FILTERS, type: "Sword" }).map((w) => w.slug)).toEqual([
    "skana-prime",
    "soma-sword",
  ]);
  expect(kept(meleeList.weapons, { ...NO_FILTERS, progenitor: true }).map((w) => w.slug)).toEqual([
    "tenet-exec",
  ]);
});

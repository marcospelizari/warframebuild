import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { stored } from "@/test/fixtures";
import { BesideBuild } from "./BesideBuild";

const advised = {
  ...stored,
  score: 1,
  shards: {
    normal: [
      { shard: "crimson" as const, score: 1.1 },
      { shard: "violet" as const, score: 1.15 },
    ],
    tauforged: [{ shard: "crimson" as const, score: 1.2 }],
    conditions: ["Topaz: counted at its cap"],
  },
  auras: [
    { unique_name: "/CP", name: "Corrosive Projection", score: 1.18 },
    { unique_name: "/RA", name: "Rifle Amp", score: 1.05 },
    { unique_name: "/WC", name: "Worthy Comradery", score: 1 },
  ],
};

test("shard steps show each slot's gain and the total; Tauforged switches the chain", () => {
  render(<BesideBuild stored={advised} metric="kill speed" />);
  const shards = screen.getByRole("heading", { name: "Archon Shards" }).parentElement!.parentElement!;
  const rows = within(shards).getAllByRole("listitem");
  expect(rows[0]).toHaveTextContent("Crimson+10%");
  expect(rows[1]).toHaveTextContent("Violet+5%");
  expect(shards).toHaveTextContent("2 shards: +15% (more shards add nothing)");
  expect(shards).toHaveTextContent("Topaz: counted at its cap");
  fireEvent.click(screen.getByRole("button", { name: "Tauforged" }));
  expect(screen.getByRole("button", { name: "Tauforged" })).toHaveAttribute("aria-pressed", "true");
  expect(shards).toHaveTextContent("1 shard: +20%");
});

test("auras best first, the best one tagged", () => {
  render(<BesideBuild stored={advised} metric="kill speed" />);
  const aura = screen.getByRole("heading", { name: "Aura" }).parentElement!;
  const rows = within(aura).getAllByRole("listitem");
  expect(rows[0]).toHaveTextContent("Corrosive ProjectionBest+18%");
  expect(rows[1]).toHaveTextContent("Rifle Amp+5%");
  expect(rows[2]).toHaveTextContent("Worthy Comraderyno gain");
});

test("Primer: shards without an aura card", () => {
  render(<BesideBuild stored={{ ...advised, auras: [] }} metric="priming" />);
  expect(screen.getByRole("heading", { name: "Archon Shards" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Aura" })).toBeNull();
});

test("no shard gains: says so", () => {
  const none = { ...advised, shards: { normal: [], tauforged: [], conditions: [] } };
  render(<BesideBuild stored={none} metric="kill speed" />);
  expect(screen.getByText("No shard helps this build.")).toBeInTheDocument();
});

test("release made before the advice: no section", () => {
  const { container } = render(<BesideBuild stored={stored} metric="kill speed" />);
  expect(container).toBeEmptyDOMElement();
});

test("a build scoring 0 (Primer): no percentages, no section", () => {
  const { container } = render(<BesideBuild stored={{ ...advised, score: 0 }} metric="priming" />);
  expect(container).toBeEmptyDOMElement();
});

const riven = {
  riven_type: "Rifle",
  replaces: "Vital Sense",
  slot_free: 1,
  positives: [
    { tag: "CC", name: "Critical Chance", text: "+222.7% Critical Chance", value: 2.227, score: 1.2 },
    { tag: "CD", name: "Critical Damage", text: "+178.2% Critical Damage", value: 1.782, score: 1.1 },
  ],
  negatives: [
    { tag: "ZM", name: "Zoom", text: "-59.4% Zoom", value: -0.594, score: 1.2 },
    { tag: "MS", name: "Multishot", text: "-59.4% Multishot", value: -0.594, score: 1.08 },
  ],
};

test("riven: traits to look for best first, then the negatives that hurt least", () => {
  render(<BesideBuild stored={stored} metric="kill speed" riven={riven} />);
  const card = screen.getByRole("heading", { name: "Riven" }).parentElement!.parentElement!;
  expect(card).toHaveTextContent("Rifle riven");
  expect(card).toHaveTextContent("on an average riven in place of Vital Sense");
  expect(card).toHaveTextContent("Where: in place of Vital Sense, the mod that costs least.");
  expect(card).toHaveTextContent("Slot order matters only for elements");
  const traits = within(card).getByRole("list", { name: "Traits to look for" });
  expect(within(traits).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "Critical Chance+20%",
    "Critical Damage+10%",
  ]);
  const negatives = within(card).getByRole("list", { name: "Negatives that hurt least" });
  expect(within(negatives).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "−Zoomno loss",
    "−Multishot−10.0%",
  ]);
});

test("no riven advice (release built without --rivens): no riven card", () => {
  render(<BesideBuild stored={advised} metric="kill speed" riven={null} />);
  expect(screen.queryByRole("heading", { name: "Riven" })).not.toBeInTheDocument();
});

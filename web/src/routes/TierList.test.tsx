import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { MeleeTierList, TierList } from "@/api/client";
import { meleeList, weaponList } from "@/test/fixtures";
import { renderPage } from "@/test/render";
import { TierListPage } from "./TierList";

const tiers = (
  guns: Record<string, TierList["tiers"][number]["guns"]>,
): TierList => ({
  release: "r1",
  category: "primary",
  build: "recommended",
  fastest: 0.4,
  level: 120,
  factions: 8,
  tiers: [
    ["S", 2],
    ["A", 4],
    ["B", 8],
    ["C", 16],
    ["D", 32],
    ["E", 64],
    ["F", null],
  ].map(([name, up_to]) => ({
    name: name as string,
    up_to: up_to as number | null,
    guns: guns[name as string] ?? [],
  })),
});

const list = tiers({
  S: [{ slug: "soma-prime", kill_time: 0.4, capped: false, partial: true }],
  B: [{ slug: "tigris-prime", kill_time: 2, capped: false, partial: false }],
  F: [{ slug: "soma", kill_time: 30, capped: true, partial: false }],
});

function serve(body: TierList) {
  const fetch = vi.fn(
    async (url: string) =>
      new Response(
        JSON.stringify(url.startsWith("/api/tiers/") ? body : weaponList),
      ),
  );
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

test("tiers with guns are shown best first with their ranges, marks and kill times", async () => {
  const fetch = serve(list);
  renderPage(() => <TierListPage category="primary" />);
  const bands = await screen.findAllByRole("region");
  expect(bands.map((b) => within(b).getByRole("heading").textContent)).toEqual([
    "Tier S",
    "Tier B",
    "Tier F",
  ]);
  expect(bands[0]).toHaveTextContent(
    "Up to 2× the fastest kill (0.8 s) · 1 gun",
  );
  expect(bands[1]).toHaveTextContent("4–8× the fastest kill (1.6–3.2 s)");
  expect(bands[2]).toHaveTextContent("Over 64× the fastest kill (25.6 s)");
  const soma = within(bands[0]!).getByRole("link", { name: /Soma Prime/ });
  expect(soma).toHaveAttribute("href", "/w/soma-prime");
  expect(soma).toHaveTextContent("0.4 s average kill");
  expect(soma).toHaveTextContent("May be stronger");
  expect(
    within(bands[2]!).getByRole("link", { name: /Soma/ }),
  ).toHaveTextContent("10 s limit");
  expect(
    screen.getByText("Soma Prime, 0.4 s average kill"),
  ).toBeInTheDocument();
  expect(
    screen.getByText("level 120 Steel Path, 8 factions"),
  ).toBeInTheDocument();
  expect(screen.getByText(/from the best build found/)).toBeInTheDocument();
  expect(fetch).toHaveBeenCalledWith("/api/tiers/primary");
  expect(document.title).toBe("Primary tier list | warframeBuild");
});

test.each(["archguns", "constructor"])(
  "an unknown class (%s) asks for one and calls no API for it",
  async (category) => {
    const fetch = serve(list);
    renderPage(() => <TierListPage category={category} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      `There is no tier list for “${category}”`,
    );
    expect(fetch).not.toHaveBeenCalledWith(`/api/tiers/${category}`);
    expect(document.title).toBe("Tier list | warframeBuild");
  },
);

test("no release yet: says the list could not load", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      url.startsWith("/api/tiers/")
        ? new Response(
            JSON.stringify({ code: "no_release", message: "no builds yet" }),
            {
              status: 503,
            },
          )
        : new Response(JSON.stringify(weaponList)),
    ),
  );
  renderPage(() => <TierListPage category="primary" />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Could not load the tier list: no builds yet",
  );
});

test("weapon type chips hide the other types, tiers unchanged", async () => {
  serve(list);
  renderPage(() => <TierListPage category="primary" />);
  const types = await screen.findByRole("group", { name: "Weapon type" });
  expect(
    within(types)
      .getAllByRole("button")
      .map((b) => b.textContent),
  ).toEqual(["All", "Rifle (2)", "Shotgun (1)"]);
  fireEvent.click(within(types).getByRole("button", { name: "Shotgun (1)" }));
  await waitFor(() => expect(screen.getAllByRole("region")).toHaveLength(1));
  const bands = screen.getAllByRole("region");
  expect(bands.map((b) => within(b).getByRole("heading").textContent)).toEqual([
    "Tier B",
  ]);
  expect(bands[0]).toHaveTextContent("4–8× the fastest kill"); // still relative to the class
  fireEvent.click(within(types).getByRole("button", { name: "All" }));
  await waitFor(() => expect(screen.getAllByRole("region")).toHaveLength(3));
});

const meleeTiers: MeleeTierList = {
  release: "r1",
  build: "recommended",
  fastest: 0.2,
  level: 120,
  factions: 8,
  tiers: [
    { name: "S", up_to: 2, weapons: [{ slug: "tenet-exec", mode: "slam", kill_time: 0.2, partial: false }] },
    {
      name: "A",
      up_to: 4,
      weapons: [
        { slug: "glaive-prime", mode: "throw", kill_time: 0.5, partial: true },
        { slug: "skana-prime", mode: "normal", kill_time: 0.7, partial: false },
      ],
    },
    ...["B", "C", "D", "E"].map((name, i) => ({ name, up_to: 2 ** (i + 3), weapons: [] })),
    { name: "F", up_to: null, weapons: [] },
  ],
};

test("melee tab: rows labelled with their mode, class chips", async () => {
  const fetch = vi.fn(async (url: string) =>
    new Response(JSON.stringify(url === "/api/melee/tiers" ? meleeTiers : meleeList)),
  );
  vi.stubGlobal("fetch", fetch);
  renderPage(() => <TierListPage category="melee" />);
  const bands = await screen.findAllByRole("region");
  expect(bands.map((b) => within(b).getByRole("heading").textContent)).toEqual(["Tier S", "Tier A"]);
  const exec = within(bands[0]!).getByRole("link", { name: /Tenet Exec/ });
  expect(exec).toHaveAttribute("href", "/w/tenet-exec");
  expect(exec).toHaveTextContent("Slam: 0.2 s per enemy");
  const glaive = within(bands[1]!).getByRole("link", { name: /Glaive Prime/ });
  expect(glaive).toHaveTextContent("Throw: 0.5 s per enemy");
  expect(glaive).toHaveTextContent("Incarnon partly calculated");
  expect(screen.getByText("Tenet Exec, 0.2 s per enemy hit")).toBeInTheDocument();
  const types = screen.getByRole("group", { name: "Weapon type" });
  expect(within(types).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "All",
    "Glaive (1)",
    "Heavy Blade (1)",
    "Sword (1)",
  ]);
  fireEvent.click(within(types).getByRole("button", { name: "Glaive (1)" }));
  await waitFor(() => expect(screen.getAllByRole("region")).toHaveLength(1));
  expect(fetch).not.toHaveBeenCalledWith("/api/tiers/melee");
  expect(document.title).toBe("Melee tier list | warframeBuild");
});

test("melee being rebuilt says so", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      url === "/api/melee/tiers"
        ? new Response(JSON.stringify({ code: "melee_rebuilding", message: "x" }), { status: 503 })
        : new Response(JSON.stringify(meleeList)),
    ),
  );
  renderPage(() => <TierListPage category="melee" />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Melee builds are being rebuilt");
});

test("the build switch ranks by the Single-target builds", async () => {
  const single = { ...list, build: "single_target" as const };
  const fetch = vi.fn(async (url: string) =>
    new Response(
      JSON.stringify(
        url === "/api/tiers/primary?build=single_target"
          ? single
          : url.startsWith("/api/tiers")
            ? list
            : weaponList,
      ),
    ),
  );
  vi.stubGlobal("fetch", fetch);
  const router = renderPage(() => <TierListPage category="primary" />);
  const group = await screen.findByRole("group", { name: "Ranked build" });
  const recommended = within(group).getByRole("button", { name: "Recommended" });
  expect(recommended).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(within(group).getByRole("button", { name: "Single-target" }));
  await waitFor(() =>
    expect(within(group).getByRole("button", { name: "Single-target" })).toHaveAttribute(
      "aria-pressed",
      "true",
    ),
  );
  expect(await screen.findByText(/how fast its Single-target build kills/)).toBeInTheDocument();
  expect(screen.getByText(/Galvanized mods get no kill stacks/)).toBeInTheDocument();
  expect(fetch).toHaveBeenCalledWith("/api/tiers/primary?build=single_target");
  // Kept in the URL, so Back and reload show the same list.
  expect(router.state.location.search).toEqual({ build: "single_target" });
});

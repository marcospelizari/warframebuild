import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { MeleeBuildsResponse } from "@/api/client";
import { meleeBuilds, meleeList, weaponList } from "@/test/fixtures";
import { AnyWeaponPage } from "./AnyWeapon";

afterEach(() => vi.unstubAllGlobals());

const glaive: MeleeBuildsResponse = {
  ...meleeBuilds,
  weapon: { slug: "glaive-prime", name: "Glaive Prime", weapon_type: "Glaive" },
  incarnon: true,
  polarities_unknown: false,
  modes: [
    {
      ...meleeBuilds.modes[1]!,
      mode: "throw",
      recommended: {
        ...meleeBuilds.modes[1]!.recommended,
        mode: "throw",
        perks: [{ tier: 2, name: "Swordsman's Flourish" }],
        assumptions: [{ id: "incarnon_form", text: "Always in Incarnon Form, as mid-mission" }],
      },
    },
  ],
};

function answer(url: string): Response {
  if (url === "/api/melee") return new Response(JSON.stringify(meleeList));
  if (url === "/api/weapons") return new Response(JSON.stringify(weaponList));
  if (url === "/api/melee/tenet-exec/builds") return new Response(JSON.stringify(meleeBuilds));
  if (url === "/api/melee/glaive-prime/builds") return new Response(JSON.stringify(glaive));
  return new Response(JSON.stringify({ code: "unknown_weapon", message: "no" }), { status: 404 });
}

function renderAt(path: string, reply: (url: string) => Response = answer) {
  const fetch = vi.fn(async (url: string) => reply(url));
  vi.stubGlobal("fetch", fetch);
  const root = createRootRoute();
  const search = (raw: Record<string, unknown>) =>
    typeof raw.mode === "string" ? { mode: raw.mode } : {};
  const weapon = createRoute({
    getParentRoute: () => root,
    path: "/w/$slug",
    validateSearch: search,
    component: function W() {
      return <AnyWeaponPage slug={weapon.useParams().slug} faction={null} mode={weapon.useSearch().mode} />;
    },
  });
  const faction = createRoute({
    getParentRoute: () => root,
    path: "/w/$slug/$faction",
    validateSearch: search,
    component: function F() {
      const p = faction.useParams();
      return <AnyWeaponPage slug={p.slug} faction={p.faction} mode={faction.useSearch().mode} />;
    },
  });
  const router = createRouter({
    routeTree: root.addChildren([weapon, faction]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, fetch };
}

test("a melee slug opens the melee page on its best mode, read-only", async () => {
  const { fetch } = renderAt("/w/tenet-exec");
  expect(await screen.findByRole("heading", { level: 1, name: "Tenet Exec" })).toBeInTheDocument();
  const attack = screen.getByRole("navigation", { name: "Attack" });
  const tabs = within(attack).getAllByRole("link");
  expect(tabs.map((t) => t.textContent)).toEqual(["Normal", "Slam"]);
  expect(within(attack).getByRole("link", { name: "Slam" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByRole("heading", { name: "Slam: Recommended" })).toBeInTheDocument();
  expect(screen.getByText("0.2 s", { selector: "summary > span" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Edit build" })).toBeNull();
  expect(fetch.mock.calls.map(([u]) => u)).not.toContain("/api/calc");
  expect(document.title).toBe("Tenet Exec build: mods, forma, arcane | warframeBuild");
});

test("mode tabs switch the build; faction links keep the mode", async () => {
  const { router } = renderAt("/w/tenet-exec");
  const attack = await screen.findByRole("navigation", { name: "Attack" });
  fireEvent.click(within(attack).getByRole("link", { name: "Normal" }));
  expect(await screen.findByRole("heading", { name: "Normal: Recommended" })).toBeInTheDocument();
  expect(router.state.location.search).toEqual({ mode: "normal" });
  expect(screen.getByText("0.5 s", { selector: "summary > span" })).toBeInTheDocument();
  const tabs = screen.getByRole("navigation", { name: "Build type" });
  expect(within(tabs).getByRole("link", { name: "Faction builds" })).toHaveAttribute(
    "href",
    "/w/tenet-exec/grineer?mode=normal",
  );
});

test("a faction build has its own page", async () => {
  renderAt("/w/tenet-exec/the-murmur?mode=slam");
  expect(await screen.findByRole("heading", { name: "Slam: against The Murmur" })).toBeInTheDocument();
  expect(document.title).toBe("Tenet Exec build against The Murmur | warframeBuild");
});

test("notes say what melee leaves out", async () => {
  renderAt("/w/tenet-exec");
  const notes = await screen.findByRole("region", { name: "How melee is calculated" });
  expect(notes).toHaveTextContent("Stance multipliers are not counted");
  expect(notes).toHaveTextContent("Combo counter at 12×");
  expect(notes).toHaveTextContent("Built-in slot polarities are unknown");
  expect(notes).not.toHaveTextContent("Incarnon");
  const stats = screen.getByRole("complementary", { name: "Calculated numbers of this build" });
  expect(stats).toHaveTextContent("Enemies hit per attack6");
  expect(stats).toHaveTextContent("Critical Chance62%");
  expect(stats).toHaveTextContent("Critical Damage3.4x");
  expect(stats).toHaveTextContent("Status38%");
  expect(stats).toHaveTextContent("Heat96.2");
  expect(stats).toHaveTextContent("Total306.7");
  expect(stats).toHaveTextContent("Attack Speed1.29");
  expect(stats).not.toHaveTextContent("INCARNON FORM");
});

test("a glaive has only the Throw tab and explains it", async () => {
  renderAt("/w/glaive-prime");
  const attack = await screen.findByRole("navigation", { name: "Attack" });
  expect(within(attack).getAllByRole("link").map((t) => t.textContent)).toEqual(["Throw"]);
  const notes = screen.getByRole("region", { name: "How melee is calculated" });
  expect(notes).toHaveTextContent("Glaive throw: throw the glaive, then detonate it in flight");
  expect(notes).toHaveTextContent("Always in Incarnon Form, as mid-mission.");
  const stats = screen.getByRole("complementary", { name: "Calculated numbers of this build" });
  expect(stats).toHaveTextContent("INCARNON EVOLUTIONSEVO IISwordsman's Flourish");
  expect(notes).not.toHaveTextContent("polarities are unknown");
});

test("melee builds being rebuilt: says so", async () => {
  renderAt("/w/tenet-exec", (url) =>
    url === "/api/melee/tenet-exec/builds"
      ? new Response(JSON.stringify({ code: "melee_rebuilding", message: "x" }), { status: 503 })
      : answer(url),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Melee builds are being rebuilt for a new version of the calculator. Gun builds are not affected.",
  );
});

const withSingle = (same: boolean): MeleeBuildsResponse => ({
  ...meleeBuilds,
  modes: meleeBuilds.modes.map((m) => ({
    ...m,
    single_target: { ...m.recommended, score: 1, kill_time: 1 },
    single_target_same: same,
  })),
});

test("melee: the Single-target tab only when it differs, and keeps the mode", async () => {
  const reply = (body: MeleeBuildsResponse) => (url: string) =>
    url === "/api/melee/tenet-exec/builds" ? new Response(JSON.stringify(body)) : answer(url);
  const { router } = renderAt("/w/tenet-exec?mode=normal", reply(withSingle(false)));
  const tabs = await screen.findByRole("navigation", { name: "Build type" });
  const single = within(tabs).getByRole("link", { name: "Single-target" });
  expect(single).toHaveAttribute("href", "/w/tenet-exec/single-target?mode=normal");
  fireEvent.click(single);
  expect(await screen.findByRole("heading", { name: "Normal: Single-target" })).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/w/tenet-exec/single-target");
  expect(document.title).toBe("Tenet Exec single-target build | warframeBuild");
});

test("melee: Recommended notes it is also the Single-target build", async () => {
  renderAt("/w/tenet-exec", (url) =>
    url === "/api/melee/tenet-exec/builds"
      ? new Response(JSON.stringify(withSingle(true)))
      : answer(url),
  );
  expect(await screen.findByText(/Also the best Single-target build/)).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Single-target" })).toBeNull();
});

test("a cold melee link asks no gun endpoints", async () => {
  const { fetch } = renderAt("/w/tenet-exec");
  expect(await screen.findByRole("heading", { level: 1, name: "Tenet Exec" })).toBeInTheDocument();
  const asked = fetch.mock.calls.map(([url]) => url);
  expect(asked.filter((u) => u.startsWith("/api/weapons/") || u.startsWith("/api/mods"))).toEqual([]);
});

test("melee: enemies reached by Melee Influence show only when there are some", async () => {
  const normal = meleeBuilds.modes[0]!;
  const reached: MeleeBuildsResponse = {
    ...meleeBuilds,
    modes: [
      {
        ...normal,
        recommended: { ...normal.recommended, crowd: { ...normal.recommended.crowd, reached: 5.4 } },
      },
      meleeBuilds.modes[1]!,
    ],
  };
  renderAt("/w/tenet-exec?mode=normal", (url) =>
    url === "/api/melee/tenet-exec/builds" ? new Response(JSON.stringify(reached)) : answer(url),
  );
  expect(await screen.findByText("Enemies reached by Melee Influence")).toBeInTheDocument();
  expect(screen.getByText("5.4")).toBeInTheDocument();
});

test("melee: no Melee Influence row without reached enemies", async () => {
  renderAt("/w/tenet-exec?mode=normal");
  expect(await screen.findByText("Enemies hit per attack")).toBeInTheDocument();
  expect(screen.queryByText("Enemies reached by Melee Influence")).toBeNull();
});

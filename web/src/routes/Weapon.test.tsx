import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { build, builds, items, weaponList } from "@/test/fixtures";
import { decode, encode, fromBuild } from "@/lib/editor";
import { WeaponPage } from "./Weapon";

afterEach(() => vi.unstubAllGlobals());

function renderAt(path: string, answer: (url: string, init?: RequestInit) => Response = ok) {
  const fetch = vi.fn(async (url: string, init?: RequestInit) => answer(url, init));
  vi.stubGlobal("fetch", fetch);
  const root = createRootRoute();
  const search = (raw: Record<string, unknown>) => (typeof raw.b === "string" ? { b: raw.b } : {});
  const weapon = createRoute({
    getParentRoute: () => root,
    path: "/w/$slug",
    validateSearch: search,
    component: function W() {
      return <WeaponPage slug={weapon.useParams().slug} faction={null} code={weapon.useSearch().b} />;
    },
  });
  const faction = createRoute({
    getParentRoute: () => root,
    path: "/w/$slug/$faction",
    validateSearch: search,
    component: function F() {
      const p = faction.useParams();
      return <WeaponPage slug={p.slug} faction={p.faction} code={faction.useSearch().b} />;
    },
  });
  const home = createRoute({ getParentRoute: () => root, path: "/", component: () => <p>home</p> });
  const router = createRouter({
    routeTree: root.addChildren([home, weapon, faction]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, fetch };
}

const edited = {
  ...build,
  slots: [{ ...build.slots[1]!, index: 0 }, ...build.slots.slice(2), { ...build.slots[0]!, mod: null, name: null, index: 7 }],
  combat: { ...build.combat, score: 1.2 },
  dps: { ...build.dps, direct_burst: 40000 },
};

function ok(url: string) {
  if (url === "/api/calc") return new Response(JSON.stringify(edited));
  if (url.startsWith("/api/mods")) return new Response(JSON.stringify(items));
  if (url === "/api/weapons") return new Response(JSON.stringify(weaponList));
  return new Response(JSON.stringify(builds));
}

test("Recommended: header, score over all enemies, grid and stats", async () => {
  renderAt("/w/soma-prime");
  expect(await screen.findByRole("heading", { level: 1, name: "Soma Prime" })).toBeInTheDocument();
  expect(await screen.findByText("Primary rifle, mastery rank 8, Incarnon")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Recommended" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByText("0.94 s")).toBeInTheDocument();
  expect(screen.getByText(/Average time to kill 3 level 120 Steel Path enemies, body shots/)).toBeInTheDocument();
  expect(screen.getByText("not killed in 10 s (40%)")).toBeInTheDocument();
  expect(screen.getByText("Mods at max rank, Orokin Catalyst installed")).toBeInTheDocument();
  expect(screen.getByText("Best of 100 mod combinations tried; a better one may exist.")).toBeInTheDocument();
  expect(screen.getByText("1 forma")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^Serration/ })).toBeInTheDocument();
  expect(document.title).toBe("Soma Prime build: mods, forma, arcane | warframeBuild");
});

test("a faction URL shows that faction's build and kills only", async () => {
  renderAt("/w/soma-prime/grineer");
  expect(await screen.findByRole("heading", { name: "Against Grineer" })).toBeInTheDocument();
  expect(screen.getByText("3.54 s")).toBeInTheDocument();
  expect(screen.queryByText("Crewman")).toBeNull();
  expect(screen.getByRole("link", { name: "Grineer" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByRole("link", { name: "Recommended" })).not.toHaveAttribute("aria-current");
  expect(screen.getByRole("link", { name: "Faction builds" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByRole("link", { name: "The Murmur" })).toHaveAttribute("href", "/w/soma-prime/the-murmur");
  expect(document.title).toBe("Soma Prime build against Grineer | warframeBuild");
});

test("the Faction builds tab opens the first faction", async () => {
  const { router } = renderAt("/w/soma-prime");
  fireEvent.click(await screen.findByRole("link", { name: "Faction builds" }));
  expect(await screen.findByRole("heading", { name: "Against Grineer" })).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/w/soma-prime/grineer");
});

test("the Primer tab shows the primer build, its numbers and no kill times", async () => {
  const { router } = renderAt("/w/soma-prime");
  fireEvent.click(await screen.findByRole("link", { name: "Primer" }));
  expect(await screen.findByRole("heading", { name: "Primer" })).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/w/soma-prime/primer");
  expect(screen.getByRole("link", { name: "Primer" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByText("4.6×")).toBeInTheDocument();
  expect(
    screen.getByText(/about 12 enemies around it take 3\.6× \(10 m blast\)/),
  ).toBeInTheDocument();
  expect(screen.getByText(/The primer fires for 2 s/)).toBeInTheDocument();
  expect(screen.queryByText(/Average time to kill/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Edit build" })).toBeNull();
  expect(screen.queryByRole("navigation", { name: "Faction" })).toBeNull();
  expect(document.title).toBe("Soma Prime primer build: status mods | warframeBuild");
});

test("a gun that is not a good primer has no Primer tab", async () => {
  const plain = {
    ...builds,
    good_primer: false,
    variants: builds.variants.map((v) => ({ ...v, primer: null })),
  };
  const answer = (url: string) =>
    url.endsWith("/builds") ? new Response(JSON.stringify(plain)) : ok(url);
  renderAt("/w/soma-prime", answer);
  expect(await screen.findByRole("link", { name: "Recommended" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Primer" })).toBeNull();
  expect(screen.queryByText("Good primer")).toBeNull();
});

test("the Primer page of a gun that is not a good primer says so", async () => {
  const plain = { ...builds, good_primer: false, variants: [{ ...builds.variants[0], primer: null }] };
  renderAt("/w/soma-prime/primer", (url) =>
    url.endsWith("/builds") ? new Response(JSON.stringify(plain)) : ok(url),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("not one of the good primers");
});

test("a good primer carries the badge", async () => {
  renderAt("/w/soma-prime");
  expect(await screen.findByText("Good primer")).toBeInTheDocument();
});

test("an unknown faction says so", async () => {
  renderAt("/w/soma-prime/nope");
  expect(await screen.findByRole("alert")).toHaveTextContent("There is no such faction build");
});

test("an unknown gun says so and links back", async () => {
  const error = { code: "unknown_weapon", message: "no such weapon", field: "slug" };
  renderAt("/w/nope", () => new Response(JSON.stringify(error), { status: 404 }));
  expect(await screen.findByRole("alert")).toHaveTextContent("There is no weapon at this address.");
  expect(screen.getByRole("link", { name: "Browse all guns" })).toBeInTheDocument();
});

test("builds not ready: a player-facing message, not the admin one", async () => {
  const error = { code: "no_release", message: "no builds yet: run `uv run wfb build-all`", field: null };
  renderAt("/w/soma-prime", (url) =>
    url.includes("/builds") ? new Response(JSON.stringify(error), { status: 503 }) : ok(url),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("Builds are being updated.");
});


test("Why this mod: the opened card says how much slower the kill gets without it", async () => {
  renderAt("/w/soma-prime");
  expect(await screen.findByText("Without it: average kill +0.25 s")).toBeInTheDocument();
});

test("editing: pick a slot, change it, see the difference to the calculated build", async () => {
  const { router, fetch } = renderAt("/w/soma-prime");
  fireEvent.click(await screen.findByRole("button", { name: "Edit build" }));
  await waitFor(() => expect(router.state.location.search).toHaveProperty("b"));
  expect(screen.getByRole("heading", { name: "Your build" })).toBeInTheDocument();
  expect(screen.queryByText(/Without it/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /^Serration.*Change mod\.$/ }));
  const dialog = await screen.findByRole("dialog", { name: "Choose a mod for slot 1" });
  expect(within(dialog).getByRole("button", { name: /Galvanized Chamber/ })).toHaveAttribute("aria-disabled", "true");
  fireEvent.click(within(dialog).getByRole("button", { name: "Leave empty" }));
  expect(await screen.findByText("0.26 s slower than the calculated build", {}, { timeout: 2000 })).toBeInTheDocument();
  expect(screen.getByText("40.0 k (−8.2 k)")).toBeInTheDocument();
  const calls = fetch.mock.calls.filter(([url]) => url === "/api/calc");
  expect(calls).toHaveLength(1); // debounced: one request for the settled edit
  expect(JSON.parse(String(calls[0]![1]!.body)).mods).toEqual(["/GalvanizedChamber"]);
  const code = router.state.location.search as { b?: string };
  expect(decode(code.b!)?.mods).toEqual(["/GalvanizedChamber"]);
  fireEvent.click(screen.getByRole("button", { name: "Back to the calculated build" }));
  expect(await screen.findByRole("heading", { name: "Recommended" })).toBeInTheDocument();
});

test("a shared ?b= link opens the edited build", async () => {
  const code = encode({ ...fromBuild(build), mods: ["/GalvanizedChamber"] }, "h");
  renderAt(`/w/soma-prime?b=${code}`);
  expect(await screen.findByRole("heading", { name: "Your build" })).toBeInTheDocument();
  expect(screen.queryByText(/older game data/)).not.toBeInTheDocument();
  expect(await screen.findByText(/slower than the calculated build/, {}, { timeout: 2000 })).toBeInTheDocument();
});

test("a broken ?b= link falls back to the calculated build with a message", async () => {
  renderAt("/w/soma-prime?b=9.nope");
  expect(await screen.findByText(/This build link could not be opened/)).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Recommended" })).toBeInTheDocument();
});

test("the grid shows the picks at once, before /calc answers", async () => {
  let answer: ((r: Response) => void) | null = null;
  const { router } = renderAt("/w/soma-prime", (url) =>
    url === "/api/calc" ? (new Promise((r) => (answer = r)) as unknown as Response) : ok(url),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Edit build" }));
  await waitFor(() => expect(router.state.location.search).toHaveProperty("b"));
  fireEvent.click(screen.getByRole("button", { name: /^Serration.*Change mod\.$/ }));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Leave empty" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: /^Serration/ })).toBeNull());
  expect(screen.getByText("Forma: calculating…")).toBeInTheDocument();
  await waitFor(() => expect(answer).not.toBeNull(), { timeout: 2000 });
  answer!(new Response(JSON.stringify(edited)));
  expect(await screen.findByText("0.26 s slower than the calculated build", {}, { timeout: 2000 })).toBeInTheDocument();
});

test("a failed /calc keeps the picks on screen and slots in the right place", async () => {
  const limited = { code: "rate_limited", message: "too many requests", field: null };
  const { router } = renderAt("/w/soma-prime", (url) =>
    url === "/api/calc" ? new Response(JSON.stringify(limited), { status: 429 }) : ok(url),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Edit build" }));
  await waitFor(() => expect(router.state.location.search).toHaveProperty("b"));
  fireEvent.click(screen.getByRole("button", { name: /^Serration.*Change mod\.$/ }));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Leave empty" }));
  expect(await screen.findByText(/Could not calculate this edit: too many requests/, {}, { timeout: 2000 })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Serration/ })).toBeNull();
  const empties = screen.getAllByRole("button", { name: "Empty slot: choose a mod" });
  fireEvent.click(empties[empties.length - 1]!);
  expect(await screen.findByRole("dialog", { name: "Choose a mod for slot 2" })).toBeInTheDocument();
});

test.each([
  ["has no clipboard", undefined],
  ["refuses the write", { writeText: () => Promise.reject(new Error("denied")) }],
])("copy link says so when the browser %s", async (_, clipboard) => {
  vi.stubGlobal("navigator", { ...navigator, clipboard });
  renderAt("/w/soma-prime");
  fireEvent.click(await screen.findByRole("button", { name: "Copy build link" }));
  expect(await screen.findByRole("button", { name: "Couldn't copy" })).toBeInTheDocument();
});

test("an old /calc error does not show while the next edit waits", async () => {
  const limited = { code: "rate_limited", message: "too many requests", field: null };
  const { router } = renderAt("/w/soma-prime", (url) =>
    url === "/api/calc" ? new Response(JSON.stringify(limited), { status: 429 }) : ok(url),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Edit build" }));
  await waitFor(() => expect(router.state.location.search).toHaveProperty("b"));
  fireEvent.click(screen.getByRole("button", { name: /^Serration.*Change mod\.$/ }));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Leave empty" }));
  expect(await screen.findByText(/Could not calculate this edit/, {}, { timeout: 2000 })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /^Galvanized Chamber[\s\S]*Change mod\.$/ }));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Leave empty" }));
  await waitFor(() => {
    const b = (router.state.location.search as { b?: string }).b;
    expect(decode(b!)?.mods).toEqual([]);
  });
  expect(screen.getByText("Calculating…")).toBeInTheDocument();
  expect(screen.queryByText(/Could not calculate this edit/)).toBeNull();
});

test("a link from older game data says it is re-scored with today's", async () => {
  const code = encode({ ...fromBuild(build), mods: ["/GalvanizedChamber"] }, "old");
  renderAt(`/w/soma-prime?b=${code}`);
  expect(await screen.findByText(/made with older game data/)).toBeInTheDocument();
});

const singleBuild = { ...build, combat: { ...build.combat, score: 2 } };
const withSingle = (same: boolean) => ({
  ...builds,
  variants: builds.variants.map((v) => ({
    ...v,
    single_target: { ...v.recommended, score: 0.5, build: singleBuild },
    single_target_same: same,
  })),
});
const serving = (body: object) => (url: string) =>
  url.endsWith("/builds") ? new Response(JSON.stringify(body)) : ok(url);

test("the Single-target tab shows its build when it differs from Recommended", async () => {
  const { router } = renderAt("/w/soma-prime", serving(withSingle(false)));
  const tabs = await screen.findByRole("navigation", { name: "Build type" });
  expect(within(tabs).getAllByRole("link").map((t) => t.textContent)).toEqual([
    "Recommended",
    "Single-target",
    "Faction builds",
    "Primer",
  ]);
  expect(screen.queryByText(/Also the best Single-target build/)).toBeNull();
  fireEvent.click(within(tabs).getByRole("link", { name: "Single-target" }));
  expect(await screen.findByRole("heading", { name: "Single-target" })).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/w/soma-prime/single-target");
  expect(screen.getByRole("link", { name: "Single-target" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByText(/Galvanized mods get no kill stacks/)).toBeInTheDocument();
  expect(screen.getByText("2 s")).toBeInTheDocument(); // the Single-target build's kill time
  expect(screen.queryByRole("navigation", { name: "Faction" })).toBeNull();
  expect(document.title).toBe("Soma Prime single-target build | warframeBuild");
});

test("no Single-target tab when Recommended is also the Single-target build", async () => {
  renderAt("/w/soma-prime", serving(withSingle(true)));
  expect(await screen.findByText(/Also the best Single-target build/)).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Single-target" })).toBeNull();
});

test("no Single-target tab nor note in a release made before it", async () => {
  renderAt("/w/soma-prime");
  expect(await screen.findByRole("link", { name: "Recommended" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Single-target" })).toBeNull();
  expect(screen.queryByText(/Single-target/)).toBeNull();
});

test("an edit from the Single-target tab is scored as Single-target", async () => {
  const { router, fetch } = renderAt("/w/soma-prime/single-target", serving(withSingle(false)));
  fireEvent.click(await screen.findByRole("button", { name: "Edit build" }));
  await waitFor(() => expect(router.state.location.search).toHaveProperty("b"));
  fireEvent.click(screen.getByRole("button", { name: /^Serration.*Change mod\.$/ }));
  const dialog = await screen.findByRole("dialog", { name: "Choose a mod for slot 1" });
  fireEvent.click(within(dialog).getByRole("button", { name: "Leave empty" }));
  await waitFor(() =>
    expect(fetch.mock.calls.filter(([url]) => url === "/api/calc")).toHaveLength(1),
  );
  const [call] = fetch.mock.calls.filter(([url]) => url === "/api/calc");
  expect(JSON.parse(String(call![1]!.body)).single_target).toBe(true);
});

const withFrame = (same: boolean) => ({
  ...builds,
  variants: builds.variants.map((v) => ({
    ...v,
    frame: { ...v.recommended, score: 0.5, build: singleBuild },
    frame_same: same,
    frame_needs: ["Overshields"],
  })),
});

test("the frame tab shows its build and the condition it needs (G118)", async () => {
  const { router } = renderAt("/w/soma-prime", serving(withFrame(false)));
  const tabs = await screen.findByRole("navigation", { name: "Build type" });
  fireEvent.click(within(tabs).getByRole("link", { name: "With frame condition" }));
  expect(await screen.findByRole("heading", { name: "With frame condition" })).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/w/soma-prime/frame");
  expect(screen.getByText("Needs Overshields.")).toBeInTheDocument();
  expect(screen.getByText("2 s")).toBeInTheDocument(); // the frame build's kill time
  expect(document.title).toBe("Soma Prime build with frame condition | warframeBuild");
});

test("no frame tab when the frame build is Recommended or there is none", async () => {
  renderAt("/w/soma-prime", serving(withFrame(true)));
  expect(await screen.findByRole("link", { name: "Recommended" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "With frame condition" })).toBeNull();
});

test("an edit from the frame tab is scored with the condition met", async () => {
  const { router, fetch } = renderAt("/w/soma-prime/frame", serving(withFrame(false)));
  fireEvent.click(await screen.findByRole("button", { name: "Edit build" }));
  await waitFor(() => expect(router.state.location.search).toHaveProperty("b"));
  fireEvent.click(screen.getByRole("button", { name: /^Serration.*Change mod\.$/ }));
  const dialog = await screen.findByRole("dialog", { name: "Choose a mod for slot 1" });
  fireEvent.click(within(dialog).getByRole("button", { name: "Leave empty" }));
  await waitFor(() =>
    expect(fetch.mock.calls.filter(([url]) => url === "/api/calc")).toHaveLength(1),
  );
  const [call] = fetch.mock.calls.filter(([url]) => url === "/api/calc");
  expect(JSON.parse(String(call![1]!.body)).frame).toBe(true);
});

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { meleeList, weaponList } from "@/test/fixtures";
import { renderPage } from "@/test/render";
import { Home } from "./Home";

const serve = (guns = weaponList) =>
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => new Response(JSON.stringify(url === "/api/melee" ? meleeList : guns))),
  );

beforeEach(() => serve());
afterEach(() => vi.unstubAllGlobals());

const search = () => screen.findByRole("combobox", { name: "Weapon name" });
const suggestions = () => screen.findByRole("listbox", { name: "Matching weapons" });

test("suggests guns as you type, with links to their pages", async () => {
  renderPage(Home);
  fireEvent.change(await search(), { target: { value: "soma" } });
  const list = await suggestions();
  const links = within(list).getAllByRole("link");
  expect(links.map((l) => l.textContent)).toEqual([
    expect.stringContaining("Soma"),
    expect.stringContaining("Soma Prime"),
    expect.stringContaining("Somatic Blade"),
    expect.stringContaining("Kuva Soma"),
  ]);
  expect(links[0]).toHaveAttribute("href", "/w/soma");
});

test("an excluded gun shows why it has no builds, without a link", async () => {
  renderPage(Home);
  fireEvent.change(await search(), { target: { value: "sirocco" } });
  const list = await suggestions();
  expect(within(list).getByText("No builds: a Drifter weapon")).toBeInTheDocument();
  expect(within(list).queryByRole("link")).toBeNull();
});

test("no match tells the player what to do; clear empties the box", async () => {
  renderPage(Home);
  const box = await search();
  fireEvent.change(box, { target: { value: "zzz" } });
  expect(await screen.findByText(/No weapon by that name/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
  expect(box).toHaveValue("");
});

test("Enter opens the first matching gun", async () => {
  const router = renderPage(Home);
  const box = await search();
  fireEvent.change(box, { target: { value: "tigris" } });
  await suggestions();
  fireEvent.submit(box.closest("form") as HTMLFormElement);
  expect(await screen.findByText("weapon page")).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/w/tigris-prime");
});

test("tiles: 30 first, filters, show all, empty result", async () => {
  renderPage(Home);
  expect(await screen.findByText("35 of 35 primaries")).toBeInTheDocument();
  const grid = () => screen.getAllByRole("link").filter((l) => l.getAttribute("href")?.startsWith("/w/"));
  expect(grid()).toHaveLength(30);
  fireEvent.click(screen.getByRole("button", { name: "Show all 35 guns" }));
  await waitFor(() => expect(grid()).toHaveLength(35));
  fireEvent.click(screen.getByRole("button", { name: "Shotgun" }));
  await waitFor(() => expect(grid().map((l) => l.textContent)).toEqual([expect.stringContaining("Tigris Prime")]));
  fireEvent.click(screen.getByRole("button", { name: "Incarnon" }));
  expect(await screen.findByText("No gun matches these filters.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(await screen.findByText("35 of 35 primaries")).toBeInTheDocument();
});

test("secondary tab and tile text", async () => {
  renderPage(Home);
  await screen.findByText("35 of 35 primaries");
  fireEvent.click(screen.getByRole("button", { name: /^Secondary/ }));
  expect(await screen.findByText("1 of 1 secondaries")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Lex Prime/ })).toHaveTextContent("Pistol, MR 8");
});

test("the intro takes the enemy level from the data", async () => {
  serve({ ...weaponList, level: 130 });
  renderPage(Home);
  expect(await screen.findByText(/tested against level 130 Steel Path enemies/)).toBeInTheDocument();
});

test("search finds melee too and labels it", async () => {
  renderPage(Home);
  fireEvent.change(await search(), { target: { value: "glaive" } });
  const list = await suggestions();
  const link = within(list).getByRole("link", { name: /Glaive Prime/ });
  expect(link).toHaveAttribute("href", "/w/glaive-prime");
  expect(link).toHaveTextContent("Melee");
  expect(link).toHaveTextContent("Glaive");
});

test("arrow keys pick a suggestion; Enter opens it", async () => {
  const router = renderPage(Home);
  const box = await search();
  fireEvent.change(box, { target: { value: "soma" } });
  const list = await suggestions();
  const options = within(list).getAllByRole("option");
  // Soma, Soma Prime, Somatic Blade (melee), Kuva Soma
  fireEvent.keyDown(box, { key: "ArrowDown" });
  expect(box).toHaveAttribute("aria-activedescendant", options[0]!.id);
  fireEvent.keyDown(box, { key: "ArrowDown" });
  expect(box).toHaveAttribute("aria-activedescendant", options[1]!.id);
  expect(options[1]).toHaveAttribute("aria-selected", "true");
  fireEvent.submit(box.closest("form") as HTMLFormElement);
  expect(await screen.findByText("weapon page")).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/w/soma-prime");
});

test("ArrowUp from the first wraps to the last; typing resets the pick", async () => {
  renderPage(Home);
  const box = await search();
  fireEvent.change(box, { target: { value: "soma" } });
  const options = within(await suggestions()).getAllByRole("option");
  fireEvent.keyDown(box, { key: "ArrowDown" });
  fireEvent.keyDown(box, { key: "ArrowUp" });
  expect(box).toHaveAttribute("aria-activedescendant", options.at(-1)!.id);
  fireEvent.change(box, { target: { value: "som" } });
  expect(box).not.toHaveAttribute("aria-activedescendant");
});

test("arrows skip guns without builds", async () => {
  renderPage(Home);
  const box = await search();
  fireEvent.change(box, { target: { value: "s" } }); // Sirocco is among them, no builds
  const list = await suggestions();
  const excluded = within(list).getByRole("option", { name: /Sirocco/ });
  expect(excluded).toHaveAttribute("aria-disabled", "true");
  const picks = within(list).getAllByRole("option").filter((o) => o !== excluded);
  for (const pick of picks) {
    fireEvent.keyDown(box, { key: "ArrowDown" });
    expect(box).toHaveAttribute("aria-activedescendant", pick.id);
  }
  fireEvent.keyDown(box, { key: "ArrowDown" }); // wraps past Sirocco
  expect(box).toHaveAttribute("aria-activedescendant", picks[0]!.id);
});

test("the Guns / Melee switch shows melee tiles with class chips", async () => {
  renderPage(Home);
  await screen.findByText("35 of 35 primaries");
  const kinds = screen.getByRole("group", { name: "Weapons" });
  fireEvent.click(within(kinds).getByRole("button", { name: "Melee" }));
  await waitFor(() =>
    expect(within(kinds).getByRole("button", { name: "Melee" })).toHaveAttribute("aria-pressed", "true"),
  );
  expect(screen.getByRole("heading", { name: "All melee weapons" })).toBeInTheDocument();
  expect(await screen.findByText("4 of 4 melee weapons")).toBeInTheDocument();
  const types = screen.getByRole("group", { name: "Weapon type" });
  expect(within(types).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "All types",
    "Glaive",
    "Heavy Blade",
    "Sword",
  ]);
  fireEvent.click(within(types).getByRole("button", { name: "Glaive" }));
  expect(await screen.findByText("1 of 4 melee weapons")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Glaive Prime/ })).toHaveTextContent("Glaive, MR 10");
});

test("the view is kept in the URL, so Back from a weapon returns to it", async () => {
  const router = renderPage(Home);
  await screen.findByText("35 of 35 primaries");
  fireEvent.click(within(screen.getByRole("group", { name: "Weapons" })).getByRole("button", { name: "Melee" }));
  await screen.findByText("4 of 4 melee weapons");
  fireEvent.click(within(screen.getByRole("group", { name: "Weapon type" })).getByRole("button", { name: "Glaive" }));
  await waitFor(() => expect(router.state.location.search).toEqual({ kind: "melee", type: "Glaive" }));
  fireEvent.click(screen.getByRole("link", { name: /Glaive Prime/ }));
  expect(await screen.findByText("weapon page")).toBeInTheDocument();
  router.history.back();
  expect(await screen.findByText("1 of 4 melee weapons")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "All melee weapons" })).toBeInTheDocument();
});

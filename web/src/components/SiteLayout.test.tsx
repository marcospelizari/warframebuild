import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { meleeList, weaponList } from "@/test/fixtures";
import { SiteLayout } from "./SiteLayout";

beforeEach(() =>
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const body = url === "/api/melee" ? meleeList : url === "/api/weapons" ? weaponList : null;
      return body ? new Response(JSON.stringify(body)) : new Response("", { status: 404 });
    }),
  ),
);
afterEach(() => vi.unstubAllGlobals());

function renderAt(path: string) {
  const root = createRootRoute({ component: SiteLayout });
  const home = createRoute({ getParentRoute: () => root, path: "/", component: () => <p>home</p> });
  const weapon = createRoute({
    getParentRoute: () => root,
    path: "/w/$slug",
    component: () => <p>weapon page</p>,
  });
  const router = createRouter({
    routeTree: root.addChildren([home, weapon]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

test("a weapon page has a header search that opens another weapon", async () => {
  const router = renderAt("/w/lex-prime");
  const box = await screen.findByRole("combobox", { name: "Weapon name" });
  fireEvent.change(box, { target: { value: "tigris" } });
  await screen.findByRole("listbox", { name: "Matching weapons" });
  fireEvent.submit(box.closest("form") as HTMLFormElement);
  await vi.waitFor(() => expect(router.state.location.pathname).toBe("/w/tigris-prime"));
  expect(box).toHaveValue("");
});

test("home has no header search (its own box is on the page)", async () => {
  renderAt("/");
  expect(await screen.findByText("home")).toBeInTheDocument();
  expect(screen.queryByRole("combobox")).toBeNull();
});

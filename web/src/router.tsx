import { createRootRoute, createRoute, createRouter } from "@tanstack/react-router";
import { SiteLayout } from "./components/SiteLayout";
import { AboutPage } from "./routes/About";
import { Home } from "./routes/Home";
import { TierListPage } from "./routes/TierList";
import { UpdatesPage } from "./routes/Updates";
import { AnyWeaponPage } from "./routes/AnyWeapon";
import { readHome } from "./lib/home-view";
import { readTiers } from "./lib/tier-view";

const rootRoute = createRootRoute({ component: SiteLayout });
// The home query keeps the Guns / Melee switch, gun tab, filters and "Show all" (Back returns to them).
const homeRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  validateSearch: readHome,
  component: Home,
});
const aboutRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/about",
  component: AboutPage,
});
const updatesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/updates",
  component: UpdatesPage,
});
// G92: /tier-list/primary, /tier-list/secondary; another class shows a message.
const tierRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/tier-list/$category",
  validateSearch: readTiers, // build switch and type chip (Back and reload keep them)
  component: function Tiers() {
    const { category } = tierRoute.useParams();
    return <TierListPage category={category} />;
  },
});
// ?b= carries an edited gun build (F1), ?mode= a melee page's attack tab (G98); anything
// else in the query is dropped.
const search = (raw: Record<string, unknown>): { b?: string; mode?: string } => ({
  ...(typeof raw.b === "string" ? { b: raw.b } : {}),
  ...(typeof raw.mode === "string" ? { mode: raw.mode } : {}),
});

const weaponRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/w/$slug",
  validateSearch: search,
  component: function Weapon() {
    const { slug } = weaponRoute.useParams();
    const { b, mode } = weaponRoute.useSearch();
    return <AnyWeaponPage slug={slug} faction={null} code={b} mode={mode} />;
  },
});
// Faction builds have their own URL (G88), e.g. /w/soma-prime/the-murmur.
const factionRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/w/$slug/$faction",
  validateSearch: search,
  component: function Faction() {
    const { slug, faction } = factionRoute.useParams();
    const { b, mode } = factionRoute.useSearch();
    return <AnyWeaponPage slug={slug} faction={faction} code={b} mode={mode} />;
  },
});

export const router = createRouter({
  routeTree: rootRoute.addChildren([homeRoute, aboutRoute, updatesRoute, tierRoute, weaponRoute, factionRoute]),
  scrollRestoration: true,
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

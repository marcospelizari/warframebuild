import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import type { Category, MeleeMode, MeleeTierList, TierBuild, TierList } from "@/api/client";
import { ApiFailure, getMelee, getMeleeTiers, getTiers, getWeapons } from "@/api/client";
import { GunTile, type Tileable } from "@/components/GunTile";
import u from "@/components/ui.module.css";
import { trim } from "@/lib/format";
import { readTiers, type TierSearch } from "@/lib/tier-view";
import { MODE_LABEL } from "@/lib/melee";
import { SITE, usePageTitle } from "@/lib/usePageTitle";
import s from "./TierList.module.css";

type Kind = Category | "melee";

const BUILDS: Record<TierBuild, string> = {
  recommended: "Recommended",
  single_target: "Single-target",
};

const CLASSES: Record<Kind, { label: string; plural: string }> = {
  primary: { label: "Primary", plural: "primaries" },
  secondary: { label: "Secondary", plural: "secondaries" },
  melee: { label: "Melee", plural: "melee weapons" },
};

/** One ranked weapon: a gun, or a melee weapon by its best mode (G98). */
type Row = { slug: string; kill_time: number; capped: boolean; partial: boolean; mode?: MeleeMode };
type Tier = { name: string; up_to: number | null; rows: Row[] };
type Ranked = { fastest: number; level: number; factions: number; tiers: Tier[] };

function fromGuns(list: TierList): Ranked {
  return { ...list, tiers: list.tiers.map((t) => ({ ...t, rows: t.guns })) };
}

function fromMelee(list: MeleeTierList): Ranked {
  return {
    ...list,
    tiers: list.tiers.map((t) => ({
      ...t,
      rows: t.weapons.map((w) => ({ ...w, capped: false })),
    })),
  };
}

function seconds(value: number): string {
  return `${trim(value, 2)} s`;
}

/** What the tier covers, e.g. "1.25–1.6× the fastest kill (0.05–0.06 s)". */
function range(tier: Tier, before: number | null, fastest: number): string {
  const from = before ?? 1;
  if (tier.up_to === null)
    return `Over ${trim(from, 2)}× the fastest kill (${seconds(from * fastest)})`;
  if (before === null)
    return `Up to ${trim(tier.up_to, 2)}× the fastest kill (${seconds(tier.up_to * fastest)})`;
  return `${trim(from, 2)}–${trim(tier.up_to, 2)}× the fastest kill (${trim(from * fastest, 2)}–${seconds(tier.up_to * fastest)})`;
}

type BandsProps = {
  list: Ranked;
  guns: Map<string, Tileable>;
  only: string | null;
  melee: boolean;
};

/** Tiers stay relative to the whole class; `only` (a weapon type) just hides the rest. */
function Bands({ list, guns, only, melee }: BandsProps) {
  const bands = list.tiers.map((tier, i) => {
    const from = list.tiers[i - 1]?.up_to ?? null; // the tier above's limit
    const shown = tier.rows.filter(
      (g) =>
        guns.has(g.slug) &&
        (only === null || guns.get(g.slug)!.weapon_type === only),
    );
    if (!shown.length) return null;
    return (
      <section
        key={tier.name}
        className={`${s.band} ${s[`t${tier.name}`]}`}
        aria-labelledby={`tier-${tier.name}`}
      >
        <h2 id={`tier-${tier.name}`} className={s.letter}>
          <span className={u.srOnly}>Tier </span>
          {tier.name}
        </h2>
        <div className={s.body}>
          <p className={s.range}>
            {range(tier, from, list.fastest)} · {shown.length}{" "}
            {melee ? "melee" : shown.length === 1 ? "gun" : "guns"}
          </p>
          <ul className={s.grid}>
            {shown.map((g) => (
              <li key={g.slug}>
                <GunTile gun={guns.get(g.slug)!}>
                  <span className="text-[13px] text-cyan">
                    {g.mode
                      ? `${MODE_LABEL[g.mode]}: ${seconds(g.kill_time)} per enemy`
                      : `${seconds(g.kill_time)} average kill`}
                  </span>
                  {g.capped && <span className={s.mark}>10 s limit</span>}
                  {g.partial && (
                    <span className={s.mark}>{melee ? "Incarnon partly calculated" : "May be stronger"}</span>
                  )}
                </GunTile>
              </li>
            ))}
          </ul>
        </div>
      </section>
    );
  });
  return <div className="mt-8 grid gap-4">{bands}</div>;
}

/** G92: one weapon class ranked S to F by its Recommended (or Single-target, G100) builds'
 * kill times. */
export function TierListPage({ category }: { category: string }) {
  const known = Object.hasOwn(CLASSES, category) ? (category as Kind) : null;
  const melee = known === "melee";
  // Build switch and type chip live in the URL, so Back and reload keep them.
  const view = readTiers(useSearch({ strict: false }));
  const navigate = useNavigate();
  const show = (next: TierSearch) =>
    void navigate({
      to: ".",
      search: readTiers(next),
      replace: true,
      resetScroll: false,
    });
  const build: TierBuild = view.build ?? "recommended"; // kept across classes
  const gunTiers = useQuery({
    queryKey: ["tiers", known, build],
    queryFn: () => getTiers(known as Category, build),
    enabled: known !== null && !melee,
  });
  const meleeTiers = useQuery({
    queryKey: ["melee-tiers", build],
    queryFn: () => getMeleeTiers(build),
    enabled: melee,
  });
  const gunList = useQuery({ queryKey: ["weapons"], queryFn: getWeapons, enabled: !melee });
  const meleeList = useQuery({ queryKey: ["melee"], queryFn: getMelee, enabled: melee });
  const tiers = {
    data: melee
      ? meleeTiers.data && fromMelee(meleeTiers.data)
      : gunTiers.data && fromGuns(gunTiers.data),
    error: melee ? meleeTiers.error : gunTiers.error,
  };
  const weapons = melee ? meleeList : gunList;
  usePageTitle(
    known
      ? `${CLASSES[known].label} tier list | ${SITE}`
      : `Tier list | ${SITE}`,
  );
  const guns = new Map<string, Tileable>((weapons.data?.weapons ?? []).map((w) => [w.slug, w]));
  const error = tiers.error ?? weapons.error;
  const fastest = tiers.data?.tiers.flatMap((t) => t.rows)[0];
  // Weapon types in this class, with counts.
  const counts = new Map<string, number>();
  for (const g of tiers.data?.tiers.flatMap((t) => t.rows) ?? []) {
    const type = guns.get(g.slug)?.weapon_type;
    if (type) counts.set(type, (counts.get(type) ?? 0) + 1);
  }
  const types = [...counts].sort((a, b) => a[0].localeCompare(b[0]));
  const chosen = known ? (view.type ?? null) : null;
  const only = chosen !== null && counts.has(chosen) ? chosen : null;

  return (
    <main className="mx-auto max-w-[1376px] px-4 pt-11 pb-16 sm:px-8">
      <div className="flex items-center justify-center gap-6">
        <span className={`${u.orn} ${u.ornLeft}`} aria-hidden="true" />
        <h1 className="m-0 font-display text-4xl leading-tight font-normal">
          Tier list
        </h1>
        <span className={u.orn} aria-hidden="true" />
      </div>
      <p className="mx-auto mt-3 mb-6 max-w-[64ch] text-center text-base leading-relaxed text-soft">
        Every weapon ranked by how fast its {BUILDS[build]} build kills Steel Path
        enemies, against the fastest of its class. Calculated, not voted.
      </p>
      <nav
        aria-label="Weapon class"
        className="flex justify-center border-b border-line"
      >
        {(Object.keys(CLASSES) as Kind[]).map((c) => (
          <Link
            key={c}
            className={u.tab}
            to="/tier-list/$category"
            params={{ category: c }}
            search={view.build ? { build: view.build } : {}}
            aria-current={c === known ? "page" : undefined}
          >
            {CLASSES[c].label}
          </Link>
        ))}
      </nav>
      {known && (
        <div role="group" aria-label="Ranked build" className="mt-4 flex flex-wrap justify-center gap-1.5">
          {(Object.keys(BUILDS) as TierBuild[]).map((b) => (
            <button
              key={b}
              type="button"
              className={u.chip}
              aria-pressed={build === b}
              onClick={() => show({ ...view, build: b })}
            >
              {BUILDS[b]}
            </button>
          ))}
        </div>
      )}
      {build === "single_target" && known && (
        <p className="mx-auto mt-3 mb-0 max-w-[64ch] text-center text-sm text-soft">
          For boss fights, where nothing dies: Galvanized mods get no kill stacks.
        </p>
      )}
      {!known ? (
        <p role="alert" className="mt-8 text-center text-soft">
          There is no tier list for “{category}”. Pick a class above.
        </p>
      ) : error instanceof ApiFailure && error.code === "melee_rebuilding" ? (
        <p role="alert" className="mt-8 text-center text-soft">
          Melee builds are being rebuilt for a new version of the calculator. Try again later.
        </p>
      ) : error ? (
        <p role="alert" className="mt-8 text-center text-soft">
          Could not load the tier list: {error.message}
        </p>
      ) : !tiers.data || !weapons.data ? (
        <p className="mt-8 text-center text-muted" aria-live="polite">
          Loading the tier list…
        </p>
      ) : (
        <>
          <dl className={s.legend}>
            <div>
              <dt>Enemies</dt>
              <dd>
                level {tiers.data.level} Steel Path, {tiers.data.factions}{" "}
                factions
              </dd>
            </div>
            {fastest && guns.has(fastest.slug) && (
              <div>
                <dt>Fastest</dt>
                <dd>
                  {guns.get(fastest.slug)!.name}, {seconds(fastest.kill_time)}{" "}
                  {melee ? "per enemy hit" : "average kill"}
                </dd>
              </div>
            )}
            <div>
              <dt>Best found</dt>
              <dd>
                kill times are from the best build found; a faster one may exist
              </dd>
            </div>
            {melee ? (
              <>
                <div>
                  <dt>Mode</dt>
                  <dd>
                    each weapon by its best attack (Normal, Slam or Throw): kill time
                    of one enemy, shared over the enemies one attack hits
                  </dd>
                </div>
                <div>
                  <dt className={s.mark}>Incarnon partly calculated</dt>
                  <dd>
                    ranked in Incarnon Form with its evolutions; the form's own mechanics
                    (spectral blades, fields, finishers) are not counted yet and may make it stronger
                  </dd>
                </div>
              </>
            ) : (
              <>
                <div>
                  <dt className={s.mark}>10 s limit</dt>
                  <dd>
                    an enemy outlived the 10 s fight: the rank is less certain
                  </dd>
                </div>
                <div>
                  <dt className={s.mark}>May be stronger</dt>
                  <dd>an Incarnon evolution is not fully calculated</dd>
                </div>
              </>
            )}
          </dl>
          <TypeFilter
            types={types}
            picked={only}
            onPick={(t) => show({ ...view, type: t ?? undefined })}
          />
          <Bands list={tiers.data} guns={guns} only={only} melee={melee} />
        </>
      )}
    </main>
  );
}

type TypeFilterProps = {
  types: [string, number][];
  picked: string | null;
  onPick: (type: string | null) => void;
};

/** Weapon type chips (Rifle, Shotgun, Bow, ...): too many guns in one class otherwise. */
function TypeFilter({ types, picked, onPick }: TypeFilterProps) {
  if (types.length < 2) return null;
  return (
    <div
      className="mt-6 flex flex-wrap justify-center gap-2"
      role="group"
      aria-label="Weapon type"
    >
      <button
        type="button"
        className={u.chip}
        aria-pressed={picked === null}
        onClick={() => onPick(null)}
      >
        All
      </button>
      {types.map(([type, n]) => (
        <button
          key={type}
          type="button"
          className={u.chip}
          aria-pressed={picked === type}
          onClick={() => onPick(type)}
        >
          {type} ({n})
        </button>
      ))}
    </div>
  );
}

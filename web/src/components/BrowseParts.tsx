import type { NO_FILTERS } from "@/lib/gun-filter";
import type { HomeView } from "@/lib/home-view";
import b from "./GunBrowser.module.css";
import { GunTile, type Tileable } from "./GunTile";
import u from "./ui.module.css";

/** Pieces of the home browser shared by guns and melee: filters, then picture tiles. */

export type BrowseFilters = typeof NO_FILTERS;

/** A browser shows part of the home view and asks the page to change it. */
export type BrowserProps<T> = {
  weapons: T[] | undefined;
  view: HomeView;
  onView: (change: Partial<HomeView>) => void;
};

type FilterProps = {
  types: string[];
  filters: BrowseFilters;
  onChange: (change: Partial<BrowseFilters>) => void;
  count: string; // "12 of 35 primaries", or a loading line
};

export function FilterRow({ types, filters, onChange, count }: FilterProps) {
  return (
    <div className="mt-5 flex flex-wrap items-center gap-2">
      <div role="group" aria-label="Weapon type" className="flex flex-wrap gap-1.5">
        {["all", ...types].map((t) => (
          <button
            key={t}
            className={u.chip}
            type="button"
            aria-pressed={filters.type === t}
            onClick={() => onChange({ type: t })}
          >
            {t === "all" ? "All types" : t}
          </button>
        ))}
      </div>
      <span aria-hidden="true" className="mx-1.5 hidden h-7 w-px bg-line sm:block" />
      <button
        className={u.chip}
        type="button"
        aria-pressed={filters.incarnon}
        onClick={() => onChange({ incarnon: !filters.incarnon })}
      >
        Incarnon
      </button>
      <button
        className={u.chip}
        type="button"
        aria-pressed={filters.progenitor}
        onClick={() => onChange({ progenitor: !filters.progenitor })}
      >
        Kuva, Tenet or Coda
      </button>
      <span className="ml-auto text-sm text-muted" aria-live="polite">
        {count}
      </span>
    </div>
  );
}

type TilesProps = {
  loaded: boolean;
  kept: Tileable[];
  limit: number;
  all: boolean;
  onAll: () => void;
  onClear: () => void;
  noun: { one: string; many: string }; // "gun" / "guns"
};

export function Tiles({ loaded, kept, limit, all, onAll, onClear, noun }: TilesProps) {
  const shown = all ? kept : kept.slice(0, limit);
  return (
    <>
      {loaded && kept.length === 0 && (
        <p className="mt-7 mb-0 text-soft">
          No {noun.one} matches these filters.{" "}
          <button className={u.lnk} type="button" onClick={onClear}>
            Clear filters
          </button>
        </p>
      )}
      <ul className={b.grid}>
        {shown.map((w) => (
          <li key={w.slug}>
            <GunTile gun={w} />
          </li>
        ))}
      </ul>
      {!all && kept.length > limit && (
        <div className="mt-6 flex justify-center">
          <button className={u.act} type="button" onClick={onAll}>
            Show all {kept.length} {noun.many}
          </button>
        </div>
      )}
    </>
  );
}

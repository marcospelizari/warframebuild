import type { MeleeItem } from "@/api/client";
import { kept as keep, NO_FILTERS, typesOf } from "@/lib/gun-filter";
import { type BrowseFilters, type BrowserProps, FilterRow, Tiles } from "./BrowseParts";

const LIMIT = 30;

/** "All melee weapons": class chips (Sword, Polearm, Glaive, ...), kind filters, tiles (G98). */
export function MeleeBrowser({ weapons, view, onView }: BrowserProps<MeleeItem>) {
  const { filters, all } = view;
  const list = weapons ?? [];
  const kept = keep(list, filters);
  const set = (change: Partial<BrowseFilters>) => onView({ filters: { ...filters, ...change }, all: false });
  return (
    <section id="browse" aria-labelledby="hb" className="pt-10">
      <h2 id="hb" className="m-0 font-display text-[34px] leading-tight font-normal">
        All melee weapons
      </h2>
      <FilterRow
        types={typesOf(list)}
        filters={filters}
        onChange={set}
        count={weapons ? `${kept.length} of ${list.length} melee weapons` : "Loading melee weapons…"}
      />
      <Tiles
        loaded={!!weapons}
        kept={kept}
        limit={LIMIT}
        all={all}
        onAll={() => onView({ all: true })}
        onClear={() => set(NO_FILTERS)}
        noun={{ one: "melee weapon", many: "melee weapons" }}
      />
    </section>
  );
}

import { useState } from "react";
import type { MeleeItem } from "@/api/client";
import { kept as keep, NO_FILTERS, typesOf } from "@/lib/gun-filter";
import { type BrowseFilters, FilterRow, Tiles } from "./BrowseParts";

const LIMIT = 30;

/** "All melee weapons": class chips (Sword, Polearm, Glaive, ...), kind filters, tiles (G98). */
export function MeleeBrowser({ weapons }: { weapons: MeleeItem[] | undefined }) {
  const [filters, setFilters] = useState(NO_FILTERS);
  const [all, setAll] = useState(false);
  const list = weapons ?? [];
  const kept = keep(list, filters);
  const set = (change: Partial<BrowseFilters>) => {
    setFilters({ ...filters, ...change });
    setAll(false);
  };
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
        onAll={() => setAll(true)}
        onClear={() => set(NO_FILTERS)}
        noun={{ one: "melee weapon", many: "melee weapons" }}
      />
    </section>
  );
}

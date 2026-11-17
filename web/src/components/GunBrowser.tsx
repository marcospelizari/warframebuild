import { useState } from "react";
import type { Category, WeaponItem } from "@/api/client";
import { browse, NO_FILTERS, typesIn } from "@/lib/gun-filter";
import { type BrowseFilters, FilterRow, Tiles } from "./BrowseParts";
import u from "./ui.module.css";

const LIMIT = 30;
const TABS: [Category, string, string][] = [
  ["primary", "Primary", "primaries"],
  ["secondary", "Secondary", "secondaries"],
];

/** "All guns": Primary / Secondary tabs, type and kind filters, picture tiles. */
export function GunBrowser({ weapons }: { weapons: WeaponItem[] | undefined }) {
  const [tab, setTab] = useState<Category>("primary");
  const [filters, setFilters] = useState(NO_FILTERS);
  const [all, setAll] = useState(false);
  const list = weapons ?? [];
  const kept = browse(list, { tab, ...filters });
  const inTab = list.filter((w) => w.category === tab).length;
  const plural = TABS.find(([id]) => id === tab)?.[2];
  const set = (change: Partial<BrowseFilters>) => {
    setFilters({ ...filters, ...change });
    setAll(false);
  };
  return (
    <section id="browse" aria-labelledby="hb" className="pt-10">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h2 id="hb" className="m-0 font-display text-[34px] leading-tight font-normal">
          All guns
        </h2>
        <div role="group" aria-label="Slot" className="flex border-b border-line">
          {TABS.map(([id, label]) => (
            <button
              key={id}
              className={u.tab}
              type="button"
              aria-pressed={tab === id}
              onClick={() => {
                setTab(id);
                setFilters({ ...filters, type: "all" });
                setAll(false);
              }}
            >
              {label}{" "}
              <span className="font-sans text-sm text-muted">
                {list.filter((w) => w.category === id).length}
              </span>
            </button>
          ))}
        </div>
      </div>
      <FilterRow
        types={typesIn(list, tab)}
        filters={filters}
        onChange={set}
        count={weapons ? `${kept.length} of ${inTab} ${plural}` : "Loading guns…"}
      />
      <Tiles
        loaded={!!weapons}
        kept={kept}
        limit={LIMIT}
        all={all}
        onAll={() => setAll(true)}
        onClear={() => set(NO_FILTERS)}
        noun={{ one: "gun", many: "guns" }}
      />
    </section>
  );
}

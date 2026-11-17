import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { getMelee, getWeapons } from "@/api/client";
import { GunBrowser } from "@/components/GunBrowser";
import { GunSearch } from "@/components/GunSearch";
import { MeleeBrowser } from "@/components/MeleeBrowser";
import u from "@/components/ui.module.css";
import { usePageTitle } from "@/lib/usePageTitle";
import h from "./Home.module.css";

export function Home() {
  const list = useQuery({ queryKey: ["weapons"], queryFn: getWeapons });
  const melee = useQuery({ queryKey: ["melee"], queryFn: getMelee });
  const [kind, setKind] = useState<"guns" | "melee">("guns");
  usePageTitle("warframeBuild: gun and melee builds for Warframe");
  return (
    <>
      <section className={h.hero}>
        <div className="mx-auto flex max-w-[1000px] flex-col items-center px-4 pt-11 pb-10 text-center sm:px-8">
          <div className="flex max-w-full items-center justify-center gap-6">
            <span className={`${u.orn} ${u.ornLeft}`} aria-hidden="true" />
            <h1 className="m-0 font-display text-4xl leading-tight font-normal">Weapon builds for Warframe</h1>
            <span className={u.orn} aria-hidden="true" />
          </div>
          <p className="mt-3 mb-6 max-w-[60ch] text-base leading-relaxed text-soft">
            Calculated mod builds for primaries, secondaries and melee, tested against
            {list.data ? ` level ${list.data.level}` : ""} Steel Path enemies. Worth checking in
            your arsenal.
          </p>
          <GunSearch list={list.data} melee={melee.data?.weapons} />
        </div>
      </section>
      <main className="mx-auto max-w-[1376px] px-4 pb-16 sm:px-8">
        <div role="group" aria-label="Weapons" className="flex justify-center border-b border-line pt-8">
          {(["guns", "melee"] as const).map((k) => (
            <button
              key={k}
              className={u.tab}
              type="button"
              aria-pressed={kind === k}
              onClick={() => setKind(k)}
            >
              {k === "guns" ? "Guns" : "Melee"}
            </button>
          ))}
        </div>
        {kind === "melee" ? (
          melee.isError ? (
            <p role="alert" className="pt-10 text-soft">
              Could not load the melee list: {melee.error.message}
            </p>
          ) : (
            <MeleeBrowser weapons={melee.data?.weapons} />
          )
        ) : list.isError ? (
          <p role="alert" className="pt-10 text-soft">
            Could not load the gun list: {list.error.message}
          </p>
        ) : (
          <GunBrowser weapons={list.data?.weapons} />
        )}
      </main>
    </>
  );
}

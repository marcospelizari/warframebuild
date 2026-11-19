import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { ApiFailure, getMeleeBuilds, type MeleeItem, type MeleeMode } from "@/api/client";
import { BuildFrame } from "@/components/BuildFrame";
import { BuildTabs } from "@/components/BuildTabs";
import { MeleeNotes } from "@/components/MeleeNotes";
import { MeleeScore } from "@/components/MeleeScore";
import { MeleeStats } from "@/components/MeleeStats";
import { ModeTabs } from "@/components/ModeTabs";
import { ModGrid } from "@/components/ModGrid";
import { WeaponHeader } from "@/components/WeaponHeader";
import { factionSlug, SINGLE_TARGET } from "@/lib/faction";
import { bestMode, MODE_LABEL } from "@/lib/melee";
import { SITE } from "@/lib/usePageTitle";
import { NotShown, Problem } from "./Weapon";

const STATUS = {
  optimal: () => "Every possible build was checked: this is the best.",
  best_found: (n: number) =>
    `Best of ${n.toLocaleString("en")} mod combinations tried; a better one may exist.`,
};

type Props = {
  slug: string;
  faction: string | null; // URL segment
  mode: string | undefined; // ?mode=
  item: MeleeItem;
};

/** A melee weapon's stored builds, read-only (G98): no editor, no /calc. */
export function MeleePage({ slug, faction, mode, item }: Props) {
  const builds = useQuery({ queryKey: ["melee-builds", slug], queryFn: () => getMeleeBuilds(slug) });
  const modes = builds.data?.modes ?? [];
  // No or unknown ?mode=: the best mode, as the tier list ranks it.
  const shown = modes.find((m) => m.mode === mode) ?? bestMode(modes);
  const factions = shown ? Object.keys(shown.factions) : [];
  const isSingle = faction === SINGLE_TARGET;
  const name =
    faction === null || isSingle ? null : factions.find((f) => factionSlug(f) === faction);

  useEffect(() => {
    document.title = isSingle
      ? `${item.name} single-target build | ${SITE}`
      : name
        ? `${item.name} build against ${name} | ${SITE}`
        : `${item.name} build: mods, forma, arcane | ${SITE}`;
  }, [item.name, name, isSingle]);

  if (builds.error) {
    const failure = builds.error instanceof ApiFailure ? builds.error : null;
    if (failure?.code === "melee_rebuilding")
      return (
        <NotShown melee text="Melee builds are being rebuilt for a new version of the calculator. Gun builds are not affected. Try again later." />
      );
    return <Problem melee error={builds.error} />;
  }
  if (!builds.data) {
    return (
      <main role="status" className="mx-auto min-h-[60vh] max-w-[1376px] px-4 py-16 text-center text-lg sm:px-8">
        Loading builds…
      </main>
    );
  }
  if (!shown) return <NotShown melee text={`No builds for ${item.name} yet.`} />;
  if (isSingle && !shown.single_target) {
    return <NotShown melee text={`${item.name} has no Single-target build yet.`} />;
  }
  if (faction !== null && !isSingle && !name) {
    return <NotShown melee text="There is no such faction build for this weapon." />;
  }
  const build = name
    ? shown.factions[name]!
    : isSingle
      ? shown.single_target!
      : shown.recommended;
  const data = builds.data;
  const current: MeleeMode = shown.mode;
  return (
    <main className="mx-auto max-w-[1376px] px-4 pt-5 pb-16 sm:px-8">
      <WeaponHeader weapon={data.weapon} item={item} />
      <ModeTabs
        slug={slug}
        faction={name ? factionSlug(name) : isSingle ? SINGLE_TARGET : null}
        modes={modes.map((m) => m.mode)}
        mode={current}
      />
      <BuildTabs
        slug={slug}
        factions={factions}
        faction={isSingle ? SINGLE_TARGET : (name ?? null)}
        level={build.combat.level}
        primer={false}
        single={shown.single_target ? (shown.single_target_same ? "same" : "tab") : null}
        mode={current}
      />
      <MeleeScore build={build} />
      <div className="mt-7 flex flex-wrap items-start gap-9">
        <div className="min-w-0 flex-[999_1_760px]">
          <BuildFrame
            title={`${MODE_LABEL[current]}: ${name ? `against ${name}` : isSingle ? "Single-target" : "Recommended"}`}
            note={STATUS[build.status](build.evaluations)}
            forma={build.forma}
          >
            <ModGrid build={build} forma={build.forma} items={data} weaponType="Melee" />
          </BuildFrame>
        </div>
        <MeleeStats build={build} />
      </div>
      <MeleeNotes
        mode={current}
        assumptions={build.assumptions}
        polaritiesUnknown={data.polarities_unknown}
      />
    </main>
  );
}

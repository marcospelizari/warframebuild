import { useQuery } from "@tanstack/react-query";
import { SITE } from "@/lib/usePageTitle";
import { Link } from "@tanstack/react-router";
import { useEffect } from "react";
import { ApiFailure, getBuilds, getMods, getWeapons } from "@/api/client";
import { BuildView } from "@/components/BuildView";
import { factionSlug, PRIMER, SINGLE_TARGET } from "@/lib/faction";

const BUSY = new Set(["no_release", "release_mismatch", "release_gone"]);

/** Page states (F5): what a player can do when there is no build to show. */
export function Problem({ error }: { error: Error }) {
  const failure = error instanceof ApiFailure ? error : null;
  let text = `Could not load this gun: ${error.message}`;
  if (failure?.status === 404) text = "There is no gun at this address.";
  else if (failure?.code && BUSY.has(failure.code))
    text = "Builds are being updated. Try again in a few minutes.";
  else if (failure?.status === 429) text = "Too many requests. Wait a moment, then reload.";
  return <NotShown text={text} />;
}

export function NotShown({ text }: { text: string }) {
  return (
    <main className="mx-auto max-w-[1376px] px-4 py-16 text-center sm:px-8">
      <p role="alert" className="m-0 text-lg text-soft">
        {text}
      </p>
      <p className="mt-4">
        <Link to="/" hash="browse">
          Browse all guns
        </Link>
      </p>
    </main>
  );
}

// waiting: the melee list is not known yet, so a 404 may still be a melee page.
type Props = { slug: string; faction: string | null; code?: string; waiting?: boolean };

export function WeaponPage({ slug, faction, code, waiting = false }: Props) {
  const builds = useQuery({ queryKey: ["builds", slug], queryFn: () => getBuilds(slug) });
  const mods = useQuery({ queryKey: ["mods", slug], queryFn: () => getMods(slug) });
  const list = useQuery({ queryKey: ["weapons"], queryFn: getWeapons });
  const variant = builds.data?.variants[0];
  const factions = variant ? Object.keys(variant.factions) : [];
  const isPrimer = faction === PRIMER;
  const isSingle = faction === SINGLE_TARGET;
  const name =
    faction === null || isPrimer || isSingle
      ? null
      : factions.find((f) => factionSlug(f) === faction);
  const gun = builds.data?.weapon.name;

  useEffect(() => {
    if (!gun) return;
    document.title = isPrimer
      ? `${gun} primer build: status mods | ${SITE}`
      : isSingle
        ? `${gun} single-target build | ${SITE}`
        : name
        ? `${gun} build against ${name} | ${SITE}`
        : `${gun} build: mods, forma, arcane | ${SITE}`;
  }, [gun, name, isPrimer, isSingle]);

  const error = builds.error ?? mods.error;
  const maybeMelee = waiting && error instanceof ApiFailure && error.status === 404;
  if (error && !maybeMelee) return <Problem error={error} />;
  if (!builds.data || !mods.data) {
    return (
      <main className="mx-auto min-h-[60vh] max-w-[1376px] px-4 py-16 text-center text-lg sm:px-8">
        Loading builds…
      </main>
    );
  }
  if (!variant) return <NotShown text={`No builds for ${builds.data.weapon.name} yet.`} />;
  if (isPrimer && !variant.primer) {
    return (
      <NotShown
        text={`${builds.data.weapon.name} is not one of the good primers, so it has no Primer build.`}
      />
    );
  }
  if (isSingle && !variant.single_target) {
    return <NotShown text={`${builds.data.weapon.name} has no Single-target build yet.`} />;
  }
  if (faction !== null && !isPrimer && !isSingle && !name) {
    return <NotShown text="There is no such faction build for this gun." />;
  }
  return (
    <BuildView
      key={slug}
      slug={slug}
      data={builds.data}
      items={mods.data}
      item={list.data?.weapons.find((w) => w.slug === slug)}
      faction={isPrimer ? PRIMER : isSingle ? SINGLE_TARGET : (name ?? null)}
      code={code}
    />
  );
}

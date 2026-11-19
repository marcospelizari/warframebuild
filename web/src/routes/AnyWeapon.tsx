import { useQuery } from "@tanstack/react-query";
import { getMelee, getWeapons } from "@/api/client";
import { MeleePage } from "./Melee";
import { WeaponPage } from "./Weapon";

type Props = { slug: string; faction: string | null; code?: string; mode?: string };

/** /w/<slug> is a gun or a melee weapon (slugs never collide, G98): the lists say which. The
 * gun page waits for the melee list unless the gun list already names the slug. */
export function AnyWeaponPage({ slug, faction, code, mode }: Props) {
  const melee = useQuery({ queryKey: ["melee"], queryFn: getMelee });
  const guns = useQuery({ queryKey: ["weapons"], queryFn: getWeapons });
  const item = melee.data?.weapons.find((w) => w.slug === slug);
  if (item) return <MeleePage slug={slug} faction={faction} mode={mode} item={item} />;
  const gun = guns.data?.weapons.some((w) => w.slug === slug);
  if (melee.isPending && !gun) {
    return (
      <main role="status" className="mx-auto min-h-[60vh] max-w-[1376px] px-4 py-16 text-center text-lg sm:px-8">
        Loading builds…
      </main>
    );
  }
  return <WeaponPage slug={slug} faction={faction} code={code} />;
}

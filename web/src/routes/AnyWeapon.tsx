import { useQuery } from "@tanstack/react-query";
import { getMelee } from "@/api/client";
import { MeleePage } from "./Melee";
import { WeaponPage } from "./Weapon";

type Props = { slug: string; faction: string | null; code?: string; mode?: string };

/** /w/<slug> is a gun or a melee weapon (slugs never collide, G98): the melee list says which. */
export function AnyWeaponPage({ slug, faction, code, mode }: Props) {
  const melee = useQuery({ queryKey: ["melee"], queryFn: getMelee });
  const item = melee.data?.weapons.find((w) => w.slug === slug);
  if (item) return <MeleePage slug={slug} faction={faction} mode={mode} item={item} />;
  return <WeaponPage slug={slug} faction={faction} code={code} waiting={melee.isPending} />;
}

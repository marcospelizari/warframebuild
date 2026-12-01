import { useState } from "react";
import type { WeaponItem, WeaponRef } from "@/api/client";
import u from "./ui.module.css";

const cap = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** Icon, name between ornaments, one meta line, Edit / copy-link buttons (canvas F-Weapon v46). */
type Props = {
  weapon: Pick<WeaponRef, "name" | "weapon_type"> & { category?: WeaponRef["category"] };
  item: Pick<WeaponItem, "image" | "mastery" | "incarnon"> | undefined;
  good?: boolean; // a good primer (G49)
  onEdit?: () => void;
};

export function WeaponHeader({ weapon, item, good = false, onEdit }: Props) {
  const [copied, setCopied] = useState<"no" | "yes" | "failed">("no");
  const meta = [
    // melee: the class alone ("Sword")
    weapon.category ? `${cap(weapon.category)} ${weapon.weapon_type.toLowerCase()}` : weapon.weapon_type,
    item ? `mastery rank ${item.mastery}` : null,
    item?.incarnon ? "Incarnon" : null,
  ].filter(Boolean);
  // No clipboard off HTTPS (e.g. a LAN address), and the browser may refuse the write.
  const copy = () => {
    if (!navigator.clipboard) return setCopied("failed");
    navigator.clipboard.writeText(window.location.href).then(
      () => setCopied("yes"),
      () => setCopied("failed"),
    );
  };
  return (
    <section className="flex flex-col items-center pt-2 pb-1 text-center">
      {item?.image && (
        <img src={item.image} alt="" className="size-[150px] object-contain sm:size-[200px]" />
      )}
      <div className="mt-2.5 flex max-w-full items-center justify-center gap-[22px]">
        <span className={`${u.orn} ${u.ornLeft}`} aria-hidden="true" />
        <h1 className="m-0 font-display text-[40px] leading-[1.05] font-normal sm:text-[56px]">
          {weapon.name}
        </h1>
        <span className={u.orn} aria-hidden="true" />
      </div>
      <p className="mt-2 mb-0 text-[15px] text-muted">{meta.join(", ")}</p>
      {good && (
        <p className="mt-2 mb-0">
          <span className={u.tag} title="Among the best Primer scores, many status types kept up, and not a top damage gun">
            Good primer
          </span>
        </p>
      )}
      <div className="mt-6 flex flex-wrap justify-center gap-2.5">
        {onEdit && (
          <button className={`${u.act} ${u.actPrimary}`} type="button" onClick={onEdit}>
            Edit build
          </button>
        )}
        <button className={u.act} type="button" onClick={copy}>
          {copied === "yes" ? "Link copied" : copied === "failed" ? "Couldn't copy" : "Copy build link"}
        </button>
      </div>
    </section>
  );
}

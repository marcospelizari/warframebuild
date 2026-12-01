import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useId, useState } from "react";
import type { MeleeItem, WeaponList } from "@/api/client";
import { type Suggestion, suggest, tagOf } from "@/lib/gun-filter";
import { GunPicture } from "./GunPicture";
import h from "./GunSearch.module.css";
import u from "./ui.module.css";

const cap = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

type Pick = Exclude<Suggestion, { kind: "excluded" }>;

type Props = {
  list: WeaponList | undefined;
  melee?: MeleeItem[];
  compact?: boolean; // the header's small box (every page but home)
};

/** Name search over guns and melee with suggestions (WAI-ARIA combobox): arrows move through
 * the results with builds, Enter opens the active one (or the first), Escape clears. */
export function GunSearch({ list, melee, compact = false }: Props) {
  const [text, setText] = useState("");
  const [active, setActive] = useState<string | null>(null); // option id
  const [shut, setShut] = useState(false); // focus left the box
  const navigate = useNavigate();
  const id = useId();
  const optionId = (p: Pick) => `${id}sugg-${p.weapon.slug}`;
  const found = list ? suggest(list.weapons, list.excluded, text, melee ?? []) : [];
  const picks = found.filter((s): s is Pick => s.kind !== "excluded");
  const current = picks.find((p) => optionId(p) === active);
  const open = found.length > 0 && !shut;

  useEffect(() => {
    if (active) document.getElementById(active)?.scrollIntoView?.({ block: "nearest" });
  }, [active]);

  const move = (step: number) => {
    if (!picks.length) return;
    const at = current ? picks.indexOf(current) : step > 0 ? -1 : picks.length;
    setActive(optionId(picks[(at + step + picks.length) % picks.length]!));
  };
  const type = (value: string) => {
    setText(value);
    setActive(null);
    setShut(false);
  };
  return (
    <form
      role="search"
      className={compact ? h.bar : u.gilt}
      style={compact ? undefined : { width: "min(760px, 100% - 12px)", boxSizing: "border-box", padding: "8px 18px 10px" }}
      onSubmit={(e) => {
        e.preventDefault();
        const go = current ?? picks[0];
        if (!go) return;
        type(""); // the header box stays on the next page
        void navigate({ to: "/w/$slug", params: { slug: go.weapon.slug } });
      }}
      onFocus={() => setShut(false)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setShut(true);
      }}
    >
      {!compact && <span className={`${u.dia} ${u.diaTop}`} aria-hidden="true" />}
      {!compact && <span className={`${u.dia} ${u.diaBottom}`} aria-hidden="true" />}
      <label htmlFor={`${id}q`} className={u.srOnly}>
        Weapon name
      </label>
      <div className="relative text-left">
        <div className={compact ? `${h.field} ${h.fieldSm}` : h.field}>
          <svg aria-hidden="true" width={compact ? 15 : 18} height={compact ? 15 : 18} viewBox="0 0 22 22" fill="none" stroke="#cfa448" strokeWidth="1.6" strokeLinecap="round">
            <circle cx="9.5" cy="9.5" r="6.5" />
            <path d="M14.5 14.5 L20 20" />
          </svg>
          <input
            id={`${id}q`}
            className={compact ? `${h.find} ${h.findSm}` : h.find}
            type="search"
            autoComplete="off"
            value={text}
            onChange={(e) => type(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") type("");
              else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault(); // keep the caret where it is
                move(e.key === "ArrowDown" ? 1 : -1);
              }
            }}
            placeholder={compact ? "Find a weapon" : "Soma Prime, Lex, Glaive Prime…"}
            role="combobox"
            aria-expanded={open}
            aria-controls={`${id}sugg`}
            aria-autocomplete="list"
            aria-activedescendant={current ? active! : undefined}
          />
          {text && (
            <button className={h.clr} type="button" onClick={() => type("")} aria-label="Clear search">
              <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round">
                <path d="M3 3 L13 13 M13 3 L3 13" />
              </svg>
            </button>
          )}
        </div>
        {open && (
          <ul
            id={`${id}sugg`}
            role="listbox"
            aria-label="Matching weapons"
            className={compact ? `${h.sugg} ${h.suggSm}` : h.sugg}
            onMouseDown={(e) => e.preventDefault()} // keep focus in the box until the click
          >
            {found.map((s) =>
              s.kind === "excluded" ? (
                <li
                  key={`x-${s.weapon.name}`}
                  role="option"
                  aria-disabled="true"
                  aria-selected="false"
                  className={`${h.sg} ${h.sgOut}`}
                >
                  <GunPicture src={null} small />
                  <span className="flex-1 text-lg">{s.weapon.name}</span>
                  <span className="text-sm">No builds: {s.weapon.reason}</span>
                </li>
              ) : (
                <li
                  key={optionId(s)}
                  id={optionId(s)}
                  role="option"
                  aria-selected={optionId(s) === active}
                  onMouseEnter={() => setActive(optionId(s))}
                >
                  <Link
                    className={`${h.sg} ${optionId(s) === active ? h.sgOn : ""}`}
                    to="/w/$slug"
                    params={{ slug: s.weapon.slug }}
                    tabIndex={-1}
                    onClick={() => type("")}
                  >
                    <GunPicture src={s.weapon.image} small />
                    <span className="min-w-0 flex-1 truncate text-lg">{s.weapon.name}</span>
                    {tagOf(s.weapon) && <span className={u.tag}>{tagOf(s.weapon)}</span>}
                    {s.kind === "melee" && <span className={u.tag}>Melee</span>}
                    <span className={`text-sm text-muted ${h.kind}`}>
                      {s.kind === "gun"
                        ? `${cap(s.weapon.category)} ${s.weapon.weapon_type.toLowerCase()}`
                        : s.weapon.weapon_type}
                    </span>
                  </Link>
                </li>
              ),
            )}
          </ul>
        )}
      </div>
      {list && text.trim() && !found.length && !shut && (
        <p className={compact ? `${h.sugg} ${h.suggSm} ${h.none}` : "mt-3 mb-0 text-left text-soft"}>
          {compact ? "No weapon by that name." : "No weapon by that name. Check the spelling, or browse all weapons below."}
        </p>
      )}
    </form>
  );
}

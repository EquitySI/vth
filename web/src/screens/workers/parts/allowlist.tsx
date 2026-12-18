import { Icon } from "../../../design/primitives/icons";
import css from "./allowlist.module.css";

// What something may do, and what it never may: a short list, each line with its mark and its words, so a refusal is
// never told by colour alone.

export interface AllowListProps {
  /** The list's heading: "It may", "Never". */
  label: string;
  items: readonly string[];
  refused?: boolean | undefined;
}

export function AllowList({ label, items, refused = false }: AllowListProps) {
  return (
    <div className={css.box}>
      <span className={css.label}>{label}</span>
      <ul className={css.list} data-refused={refused || undefined} aria-label={label}>
        {items.map((item) => (
          <li key={item} className={css.item}>
            <span className={css.mark} aria-hidden="true">
              <Icon name={refused ? "close" : "check"} size={14} />
            </span>
            <span>{item}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

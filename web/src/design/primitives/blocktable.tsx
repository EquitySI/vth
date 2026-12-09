import css from "./blocktable.module.css";
import { HintButton } from "./hint";
import type { Tone } from "./text";

// Several blocks of the same figures side by side, one figure a row, so each is read across: the result of a fit
// beside what it is compared with. One column can be marked as the result, in a word and a tint.

export interface BlockColumn {
  title: string;
  /** Under the title: what the block is. */
  note?: string | undefined;
  /** The word that marks this block ("Result"); its column is tinted. */
  mark?: string | undefined;
}

export interface BlockRow {
  label: string;
  /** One value per column. Two figures that belong together are written with a slash. */
  values: readonly (string | readonly string[])[];
  tones?: readonly (Tone | undefined)[] | undefined;
  /** What the figure means: asked of its name by hover, focus or tap. */
  hint?: string | undefined;
}

export interface BlockTableProps {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  columns: readonly BlockColumn[];
  rows: readonly BlockRow[];
}

export function BlockTable({ label, columns, rows }: BlockTableProps) {
  return (
    <table className={css.table} data-columns={columns.length}>
      <caption className={css.hidden}>{label}</caption>
      <thead>
        <tr>
          <th scope="col" className={css.corner}>
            <span className={css.hidden}>Figure</span>
          </th>
          {columns.map((column) => (
            <th key={column.title} scope="col" className={css.head} data-marked={column.mark ? true : undefined}>
              <span className={css.title}>{column.title}</span>
              {column.mark ? <span className={css.mark}>{column.mark}</span> : null}
              {column.note ? <span className={css.note}>{column.note}</span> : null}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.label}>
            <th scope="row" className={css.rowHead}>
              {row.hint ? <HintButton lines={[row.hint]}>{row.label}</HintButton> : row.label}
            </th>
            {row.values.map((value, index) => (
              <td key={columns[index]?.title ?? index} className={css.value} data-marked={columns[index]?.mark ? true : undefined} data-tone={row.tones?.[index]}>
                {typeof value === "string"
                  ? value
                  : value.map((part, at) => (
                      <span key={`${at}:${part}`} className={css.part}>
                        {at > 0 ? "/ " : ""}
                        {part}
                      </span>
                    ))}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

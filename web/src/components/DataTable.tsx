import { useI18n } from "../lib/i18n";

const fmt = (v: unknown): string => {
  if (v === null || v === undefined) return "–";
  if (typeof v === "number") {
    if (Number.isInteger(v)) return v.toLocaleString("en-US");
    return Math.abs(v) >= 1000 ? v.toLocaleString("en-US", { maximumFractionDigits: 2 }) : String(Number(v.toPrecision(7)));
  }
  return String(v);
};

/** A plain table for query results; numbers are right-aligned. */
export function DataTable({ columns, rows, max = "28rem" }: { columns: string[]; rows: unknown[][]; max?: string }) {
  const { t } = useI18n();
  return (
    <div className="overflow-auto" style={{ maxHeight: max }}>
      <table className="grid">
        <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((v, j) => (
                <td key={j} className={typeof v === "number" ? "text-right tabular-nums" : "whitespace-nowrap"}>{fmt(v)}</td>
              ))}
            </tr>
          ))}
          {rows.length === 0 && <tr><td colSpan={Math.max(1, columns.length)} className="text-muted">{t("shared.noRows")}</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

export { fmt };

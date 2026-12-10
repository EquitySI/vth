import type { ColumnInfo, SqlLimits, SqlReason } from "../../design/contract/datasets";
import { kindOf } from "./filters";

// The SQL view (Spec 16 section 18.13, Spec 27 section 13): one SELECT over the table `data`, the query the
// editor starts with, the examples offered, and what the box says about itself.

export const SQL_PAGE = 100;

export function sqlNote(limits: SqlLimits): string {
  return `Read-only. One SELECT over the table data, this dataset only. Up to ${limits.timeout_s} s and ${limits.memory_mb} MB.`;
}

export const STARTER_QUERY = "SELECT *\nFROM data\nLIMIT 100";

export interface Example {
  id: string;
  title: string;
  sql: string;
}

/** A few queries that run on this dataset, from the columns it has. */
export function exampleQueries(columns: readonly ColumnInfo[], symbols: readonly string[]): Example[] {
  const names = new Set(columns.map((column) => column.name));
  const symbol = (symbols[0] ?? "BTCUSDT").replace(/'/g, "''");
  const examples: Example[] = [
    {
      id: "latest",
      title: `The last 100 bars of ${symbols[0] ?? "a symbol"}`,
      sql: `SELECT *\nFROM data\nWHERE symbol = '${symbol}'\nORDER BY datetime DESC\nLIMIT 100`,
    },
  ];
  if (names.has("close")) {
    const volume = names.has("volume") ? ", avg(volume) AS avg_volume" : "";
    examples.push({
      id: "per-symbol",
      title: "Bars and price range per symbol",
      sql: `SELECT symbol, count(*) AS bars, min(close) AS low, max(close) AS high${volume}\nFROM data\nGROUP BY symbol`,
    });
  }
  if (names.has("volume")) {
    examples.push({
      id: "volume",
      title: "The busiest bars",
      sql: "SELECT datetime, symbol, close, volume\nFROM data\nWHERE volume > 15000\nORDER BY volume DESC\nLIMIT 20",
    });
  }
  return examples;
}

/** "datetime (time), symbol (text), close (number)". */
export function columnList(columns: readonly ColumnInfo[]): string {
  return columns.map((column) => `${column.name} (${kindOf(column)})`).join(", ");
}

export const ERROR_TITLE: Record<SqlReason, string> = {
  not_select: "Not run: this view only reads",
  syntax: "The query failed",
  forbidden: "Not run: it reads outside the dataset",
  timeout: "The query ran too long",
  memory: "The query needed too much memory",
  too_long: "Not run: the query is too long",
  unsupported: "Not run: SQL is not available here",
};

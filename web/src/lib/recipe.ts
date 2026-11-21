/** The data recipe of an alpha (what its df is built from): the shape the server validates. */
export interface Recipe {
  instruments: string[];
  interval?: string;
  read_at?: Record<string, string>;
  align_to?: string;
  tolerance_hours?: number;
  start?: string;
  end?: string;
}

export const recipeOf = (d: unknown): Recipe | null =>
  d && typeof d === "object" && Array.isArray((d as Recipe).instruments) ? (d as Recipe) : null;

/** One line: "VN30F1M +2 · 60m · clock VN30F1M". */
export const recipeLine = (r: Recipe): string =>
  `${r.instruments[0]}${r.instruments.length > 1 ? ` +${r.instruments.length - 1}` : ""} · ${r.interval ?? "stored size"}${r.align_to ? ` · clock ${r.align_to}` : ""}`;

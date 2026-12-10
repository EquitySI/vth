/** The `vth` commands of the alphas area: one function per command the UI uses. */
import type { Schemas } from "./client";
import { opt, run } from "./cli";
import type { MarketSymbols, Universe } from "../design/contract/universe";
import type { EditorKind, PoolPortfolio, WeightMethod } from "./alphas-types";

type Obj = Record<string, unknown>;
const json = (v: unknown) => JSON.stringify(v);

export * from "./alphas-types";

// -- alphas, editor ---------------------------------------------------------------------------

export const alphasList = async () => (await run<{ items: Schemas["AlphaModel"][] }>(["alphas", "list"])).items;

export const alphaSource = (name: string) => run<Schemas["AlphaSource"]>(["alphas", "source", name]);

/** `alphas show NAME` (`vt.alphas.show.v1`): the alpha with its lookback, tags and parameters, and its universe, which is
 * `null` for an alpha over `instruments` (Spec 27 section 15.7). */
export interface AlphaShown {
  name: string;
  description: string;
  file: string | null;
  source_hash: string | null;
  data: Obj | null;
  lookback: number | null;
  tags: string[];
  params: Schemas["ParamModel"][];
  universe: Universe | null;
}

export const alphaShow = (name: string) => run<AlphaShown>(["alphas", "show", name]);

/** `data markets list` (`vt.data.markets.v1`, Spec 27 section 15.6): every broker market with its symbol list. The PC
 * ranks a market that has no list yet, from the source's public market data, and keeps it. */
export const universeMarkets = async () => (await run<{ items: MarketSymbols[] }>(["data", "markets", "list"])).items;

export const saveAlpha = (name: string, source: string, etag?: string) =>
  run<Schemas["SaveResult"]>(["alphas", "save", name, "-", ...opt("if-match", etag)], source);

/** `alphas save NAME --data '{"universe": {...}}' [--if-match ETAG]` (`vt.alphas.save.v1`, Spec 27 section 15.7): rewrites only the
 * `data=` of the alpha and answers with the new etag, the universe, the profiles that fit it and its currency (`null` while its
 * markets differ). */
export interface UniverseSaved {
  name: string;
  etag: string;
  universe: Universe;
  profiles: string[];
  currency: string | null;
}

export const saveUniverse = (name: string, universe: Universe, etag?: string | null) =>
  run<UniverseSaved>(["alphas", "save", name, "--data", json({ universe }), ...opt("if-match", etag)]);

export const deleteAlpha = (name: string) => run(["alphas", "delete", name]);

export const lintSource = (source: string) =>
  run<{ ok: boolean; diagnostics: Schemas["ValidateResponse"]["diagnostics"] }>(["alphas", "lint", "-"], source);

export const suggestName = () => run<{ name: string }>(["alphas", "suggest-name"]);

export const libraryRows = async () => (await run<{ items: Schemas["LibraryRow"][] }>(["alphas", "library"])).items;

export const poolOf = (alphas: string[]) => run<Schemas["PoolResult"]>(["alphas", "pool", ...alphas]);

// -- the weighted pool (`vth alphas pool A B --weights ...`, PORT-00) ------------------------

/** The argv of a weighted pool call; custom weights go as repeated `--weight alpha=value`. */
export function weightedPoolArgv(alphas: string[], method: WeightMethod, custom?: Record<string, number>): string[] {
  const extra = method === "custom" ? alphas.flatMap((a) => ["--weight", `${a}=${custom?.[a] ?? ""}`]) : ["--weights", method];
  return ["alphas", "pool", ...alphas, "--no-suggest", ...extra];
}

export const weightedPool = (alphas: string[], method: WeightMethod, custom?: Record<string, number>) =>
  run<Schemas["PoolResult"] & { portfolio: PoolPortfolio }>(weightedPoolArgv(alphas, method, custom));

export const newAlphaPreview = (b: { name?: string | null; template: string; data?: Obj | null }) =>
  run<Schemas["AlphaPreview"]>(["alphas", "new", ...(b.name ? [b.name] : []), "--template", b.template, "--show", ...opt("data", b.data ? json(b.data) : "")]);

export const createAlpha = (b: { name?: string | null; template: string; data?: Obj | null }) =>
  run<Schemas["AlphaSource"]>(["alphas", "new", ...(b.name ? [b.name] : []), "--template", b.template, ...opt("data", b.data ? json(b.data) : "")]);

export const editorAsk = (kind: EditorKind, source: string, line: number, column: number, dataset?: string) =>
  run<Obj>(["editor", kind, "-", "--line", line, "--column", column, ...opt("dataset", dataset)], source);

/** The plugin calls of the desktop app (UX-08o, apps/desktop/docs/rest-only-plugin-features.md). The app has no
 *  `vth serve`, so the reads the browser makes over REST run here as the read-only `plugins` commands of its
 *  allow-list: `catalog`, `entry`, `asset`, `offers`, `js-list`, `js-file`, `js-datasets` and `js-history`. Each
 *  answers what its REST route answers, from the same service.
 *
 *  Nothing here changes a plugin. A command cannot tell the app from any other program that starts `vth`, and the app
 *  has no terminal to show a pairing code on, so `plugins offers` says every kind changes only by a command typed in a
 *  terminal, and the page shows that command. A change call (prepare, apply, its job, pin, pairing) is refused here
 *  before it reaches anything. */
import { ApiError as CliError, run } from "./cli";
import { transport, type Envelope } from "./transport";
import { ApiError } from "../design/contract/common";
import type {
  CatalogEntryText,
  CatalogListing,
  ChangeOffers,
  JsDataset,
  JsHistory,
  JsHistoryQuery,
  JsPluginItem,
  JsPluginsList,
} from "./plugins";

/** The reason of every change refused in the app (`plugins offers` gives it to each kind the page would change). */
export const DESKTOP_REASON = "desktop_app";

const DESKTOP_MESSAGE = "The desktop app changes no plugin: run this command in a terminal on this PC.";

/** A failed command as the Plugins page shows errors. */
function viewOf(error: unknown, command: string): ApiError {
  if (error instanceof CliError) {
    const network = error.kind === "NETWORK" || error.kind === "UNAVAILABLE";
    return new ApiError({ code: error.kind, message: error.message, problems: [], retryable: network, command });
  }
  return new ApiError({ code: "NETWORK", message: "Cannot reach vth.", problems: [], retryable: true, command });
}

async function read<T>(argv: string[]): Promise<T> {
  try {
    return await run<T>(argv);
  } catch (error) {
    throw viewOf(error, argv.slice(0, 2).join(" "));
  }
}

/** The refusal of every change call in the app; nothing is run. */
export function refuseChange(): Promise<never> {
  return Promise.reject(
    new ApiError({ code: "FORBIDDEN", message: DESKTOP_MESSAGE, problems: [{ field: "reason", message: DESKTOP_REASON }], retryable: false, command: null }),
  );
}

export const desktopCatalog = (): Promise<CatalogListing> => read<CatalogListing>(["plugins", "catalog", "--kind", "all"]);

export const desktopOffers = (): Promise<ChangeOffers> => read<ChangeOffers>(["plugins", "offers"]);

export const desktopEntry = (id: string, version: string): Promise<CatalogEntryText> => read<CatalogEntryText>(["plugins", "entry", id, "--version", version]);

interface Encoded {
  media: string;
  size: number;
  encoding: "base64";
  data: string;
}

const bytesOf = (data: string): Uint8Array<ArrayBuffer> => {
  const text = atob(data);
  const bytes = new Uint8Array(text.length);
  for (let index = 0; index < text.length; index += 1) bytes[index] = text.charCodeAt(index);
  return bytes;
};

/** `/api/v1/plugins/assets/<source>/<revision>/<path>`, the address the catalog gives a picture, as its three parts. */
export function assetParts(url: string): [string, string, string] | null {
  const found = /^\/api\/v1\/plugins\/assets\/([^/]+)\/([^/]+)\/(.+)$/.exec(url);
  return found ? [decodeURIComponent(found[1]!), decodeURIComponent(found[2]!), decodeURIComponent(found[3]!)] : null;
}

/** One picture of the catalog: the bytes `plugins asset` read and checked, of the types `allowed` names only. */
export async function desktopAsset(url: string, allowed: ReadonlySet<string>): Promise<Blob> {
  const parts = assetParts(url);
  if (parts === null) throw viewOf(new CliError("NOT_FOUND", "not a picture of the catalog"), "plugins asset");
  const file = await read<Encoded>(["plugins", "asset", ...parts]);
  if (!allowed.has(file.media)) throw viewOf(new CliError("INVALID", `the picture is ${file.media}`), "plugins asset");
  return new Blob([bytesOf(file.data)], { type: file.media });
}

/** `vth plugins js-list`, with the id of each item the page builds its addresses from, as the REST list gives it. */
export async function desktopJsList(): Promise<JsPluginsList> {
  const listing = await run<JsPluginsList & { installed: { plugin_id?: string }[] }>(["plugins", "js-list"]);
  const items = listing.items.map((item, index) => ({ ...item, id: listing.installed[index]?.plugin_id ?? item.id }) as JsPluginItem);
  return { ...listing, schema: "vt.plugins.js.list.v1", items };
}

/** A read of the host API the command refused: the code a plugin gets and the message. */
export class HostReadError extends Error {
  constructor(
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

/** The code of a refused host read: the one the command names (`details.host_code`: `PERMISSION`, `INVALID`), else
 *  `NOT_FOUND` for what is not there and `INTERNAL` for the rest. */
export function hostCodeOf(envelope: Envelope): string {
  const named = envelope.error?.details?.["host_code"];
  if (typeof named === "string") return named;
  return envelope.error?.code === "DATA_ERROR" ? "NOT_FOUND" : "INTERNAL";
}

async function hostRead<T>(argv: string[]): Promise<T> {
  const envelope = (await (await transport()).run(argv)) as Envelope<T>;
  if (!envelope.ok || envelope.data === undefined) throw new HostReadError(hostCodeOf(envelope), envelope.error?.message ?? "the read failed");
  return envelope.data;
}

export async function desktopJsDatasets(id: string): Promise<JsDataset[]> {
  return (await hostRead<{ datasets: JsDataset[] }>(["plugins", "js-datasets", id])).datasets;
}

export async function desktopJsHistory(id: string, query: JsHistoryQuery): Promise<JsHistory> {
  const argv = ["plugins", "js-history", id, "--dataset", query.dataset];
  if (query.symbols && query.symbols.length > 0) argv.push("--symbols", query.symbols.join(","));
  if (query.start) argv.push("--start", query.start);
  if (query.end) argv.push("--end", query.end);
  if (query.limit !== undefined) argv.push("--limit", String(query.limit));
  const { datetime, symbol, open, high, low, close, volume } = await hostRead<JsHistory & { id: string }>(argv);
  return { datetime, symbol, open, high, low, close, volume };
}

/** `/plugins-static/<owner>/<name>/<folder>/<path>`, the address of a plugin's file, as its four parts. */
export function staticParts(url: string): { id: string; folder: string; path: string } | null {
  const found = /^\/plugins-static\/([^/]+)\/([^/]+)\/([^/]+)\/(.+)$/.exec(url);
  if (!found) return null;
  const [owner, name, folder, path] = found.slice(1).map((part) => decodeURIComponent(part));
  return { id: `${owner}/${name}`, folder: folder!, path: path! };
}

async function fileOf(url: string): Promise<Encoded> {
  const parts = staticParts(url);
  if (parts === null) throw new Error(`${url} is not a file of an installed plugin`);
  try {
    return await run<Encoded>(["plugins", "js-file", parts.id, parts.folder, parts.path]);
  } catch (error) {
    throw new Error(`${url}: ${error instanceof Error ? error.message : "the file could not be read"}`);
  }
}

/** A plugin's file as text (its page, a script, a style sheet). */
export async function desktopFileText(url: string): Promise<string> {
  return new TextDecoder().decode(bytesOf((await fileOf(url)).data));
}

/** A plugin's file as a `data:` address (an image of its page). */
export async function desktopFileData(url: string): Promise<string> {
  const file = await fileOf(url);
  return `data:${file.media};base64,${file.data}`;
}

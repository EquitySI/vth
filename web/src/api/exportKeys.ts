/** Export keys through the gateway (`vth export keys ...`, Spec 38 section 2.5).
 *
 *  The plain key is in the answer of `create` only. `createKey` is a plain async function, not a
 *  query or a mutation, so no cache keeps its answer: the key lives only in the caller's state. */
import { useQuery } from "@tanstack/react-query";
import { run } from "./cli";
import { isDesktop } from "./desktop";

export const TOPICS = ["orders", "accounts", "executions", "paper", "runs"] as const;
export type Topic = (typeof TOPICS)[number];

export const EVENTS_PATH = "/api/v1/export/events";
export const MCP_PATH = "/api/v1/export/mcp";
const KEY_RE = /^vtk_[A-Za-z0-9_-]{43}$/;

export type KeyState = "active" | "revoked" | "expired";

/** One row of `export keys list` (`vt.export.keys.v1`); it never carries a key or a hash. */
export interface ExportKeyRow {
  id: string;
  name: string;
  hint: string;
  topics: string[];
  origins: string[];
  created_at: string;
  expires_at: string | null;
  state: KeyState;
  last_used_at: string | null;
  last_ip: string | null;
  last_origin: string | null;
  last_user_agent: string | null;
  use_count: number;
}

export interface KeyUse {
  ip: string;
  origin: string;
  user_agent: string;
  route: string;
  first_seen: string;
  last_seen: string;
  count: number;
}

/** `export keys show` (`vt.export.key.v1` without `key`). */
export interface ExportKeyDetail extends ExportKeyRow {
  uses: KeyUse[];
}

export interface RevokeResult {
  revoked: number;
  ids: string[];
}

export interface CreateInput {
  name: string;
  topics: readonly Topic[];
  origins: readonly string[];
  expiresDays: number | null;
  /** The origin the addresses start with; null leaves it to the CLI's own default. */
  base: string | null;
}

/** What the one-time panel shows: the key and the texts to copy, as `create` answered them. */
export interface NewKey {
  id: string;
  name: string;
  hint: string;
  topics: Topic[];
  origins: string[];
  created_at: string;
  expires_at: string | null;
  key: string;
  events: string;
  eventsWithKey: string | null;
  mcp: string;
  header: string;
  curl: string;
  mcpConfig: string;
}

export const keyQueries = { list: ["export-keys"] as const, show: (id: string) => ["export-key", id] as const };

/** The origin every address starts with: this page's own, the server it was loaded from. The desktop app's page is
 * served by the app itself, not by a server, so it names none and the CLI points the addresses at its default server. */
export const connectionBase = (): string | null => (isDesktop() ? null : window.location.origin);

export const maskedKey = (hint: string): string => `vtk_…${hint}`;

/** Options use the `--name=value` form. The name is positional, so a name that starts with `-` gets a
 *  command-line usage error before the server's name check, and nothing is created. */
export function createArgv(input: CreateInput): string[] {
  return [
    "export", "keys", "create", input.name,
    ...input.topics.map((topic) => `--topic=${topic}`),
    ...input.origins.map((origin) => `--origin=${origin}`),
    ...(input.expiresDays === null ? [] : [`--expires-days=${input.expiresDays}`]),
    ...(input.base === null ? [] : [`--base-url=${input.base}`]),
  ];
}

/** Web origins typed one per line; blank lines are dropped. */
export const parseOrigins = (text: string): string[] =>
  text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);

const text = (value: unknown): value is string => typeof value === "string" && value.length > 0;
const record = (value: unknown): Record<string, unknown> =>
  typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {};

/** The answer of `create` checked field by field. The error names no value, so no key reaches an
 *  error message, a log or the page. */
export function parseCreated(data: unknown): NewKey {
  const d = record(data);
  const urls = record(d.urls);
  const config = record(d.mcp_config);
  const bearer = record(config.headers).Authorization;
  const key = d.key;
  const valid = text(key) && KEY_RE.test(key) && text(d.id) && text(d.name) && text(d.hint)
    && text(urls.events) && text(urls.mcp) && text(d.curl) && config.url === urls.mcp
    && bearer === `Bearer ${key}` && (urls.events_with_key === undefined || text(urls.events_with_key));
  if (!valid) throw new Error("the answer to export keys create is not in the expected shape; no key was shown");
  const strings = (value: unknown): string[] => (Array.isArray(value) ? value.filter((entry): entry is string => typeof entry === "string") : []);
  return {
    id: d.id as string,
    name: d.name as string,
    hint: d.hint as string,
    topics: strings(d.topics).filter((topic): topic is Topic => (TOPICS as readonly string[]).includes(topic)),
    origins: strings(d.origins),
    created_at: typeof d.created_at === "string" ? d.created_at : "",
    expires_at: typeof d.expires_at === "string" ? d.expires_at : null,
    key,
    events: urls.events as string,
    eventsWithKey: (urls.events_with_key as string | undefined) ?? null,
    mcp: urls.mcp as string,
    header: `Authorization: ${bearer}`,
    curl: d.curl as string,
    mcpConfig: JSON.stringify({ url: urls.mcp, headers: { Authorization: bearer } }, null, 2),
  };
}

export async function createKey(input: CreateInput): Promise<NewKey> {
  return parseCreated(await run<unknown>(createArgv(input)));
}

export const listKeys = async (): Promise<ExportKeyRow[]> =>
  (await run<{ keys: ExportKeyRow[] }>(["export", "keys", "list"])).keys;

export const showKey = (id: string): Promise<ExportKeyDetail> => run<ExportKeyDetail>(["export", "keys", "show", id]);

export const revokeKey = (id: string): Promise<RevokeResult> => run<RevokeResult>(["export", "keys", "revoke", id]);

export const revokeAll = (): Promise<RevokeResult> => run<RevokeResult>(["export", "keys", "revoke", "--all"]);

export const useExportKeys = () => useQuery({ queryKey: keyQueries.list, queryFn: listKeys });

export const useExportKey = (id: string | null) =>
  useQuery({ queryKey: keyQueries.show(id ?? ""), enabled: id !== null, queryFn: () => showKey(id!) });

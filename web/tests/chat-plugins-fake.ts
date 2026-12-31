import { vi } from "vitest";
import type { CatalogItem, ChangeOffers } from "../src/api/plugins";
import type { HarnessRow } from "../src/screens/chat/providers";
import { item, listing, offers, pairable } from "../src/screens/plugins/testing";

// What the chat and agent tests read of harnesses and plugins: the rows of `chat harnesses list` as this vth and an older
// one send them, and the two reads of the plugin API the Install button needs, answered by a fake `fetch`.

/** A row that a vth from before the harness plugins sends: no `provider_id`, no `state`, no `plugin`. */
export const oldRow = (name: string, over: Partial<HarnessRow> = {}): HarnessRow => ({
  name,
  display_name: name,
  status: "ready",
  detected: true,
  path: `/bin/${name}`,
  version: "1",
  enabled: true,
  default_model: "",
  extra_args: [],
  login_hint: null,
  last_turn: null,
  ...over,
});

export const row = (name: string, over: Partial<HarnessRow> = {}): HarnessRow => oldRow(name, { provider_id: name, state: "ready", hint: null, models: [], efforts: [], ...over });

/** The row of a harness that a chat or an agent names and nothing on the PC serves. */
export const missingRow = (name: string, plugin: string | null, over: Partial<HarnessRow> = {}): HarnessRow =>
  row(name, {
    status: "no_plugin",
    detected: false,
    path: null,
    version: null,
    state: "not-installed",
    plugin,
    hint: plugin ? `The harness '${name}' is in the plugin '${plugin}'. Run: vth plugins install ${plugin}` : `No harness '${name}' is installed. Look for its plugin with: vth plugins catalog --kind harness.`,
    ...over,
  });

/** A harness of the catalog: a package, as the change API knows it. */
export const harnessEntry = (id: string, title: string, over: Partial<CatalogItem> = {}): CatalogItem =>
  item({ id, owner: id.split(/[./]/)[0] ?? "", name: id, title, kind: "harness" as CatalogItem["kind"], plugin_kind: "harness" as CatalogItem["plugin_kind"], summary: `${title} in the chat.`, permissions: [], cover: null, latest: "1.2.0", ...over });

export const CLAUDE_CODE = harnessEntry("equitysi.claude-code", "Claude Code");

/** Answers `GET /api/v1/plugins/catalog` and `GET /api/v1/plugins/changes`; null is a server that refuses. */
export function fakePlugins({ entries = [CLAUDE_CODE], may = pairable() }: { entries?: CatalogItem[] | null; may?: ChangeOffers | null } = {}) {
  const calls: string[] = [];
  const answer = (value: unknown) => new Response(JSON.stringify(value ?? { error: { code: "ERROR", message: "refused" } }), { status: value ? 200 : 500, headers: { "Content-Type": "application/json" } });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push(`${init?.method ?? "GET"} ${url}`);
      return answer(url.includes("/plugins/catalog") ? entries && listing(entries) : url.includes("/plugins/changes") ? may : null);
    }),
  );
  return calls;
}

export { offers, pairable };

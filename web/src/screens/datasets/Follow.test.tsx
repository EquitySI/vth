import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../../api/transport";
import type { DatasetRow } from "../../design/contract/datasets";
import { I18nBridge } from "../../i18n";
import { I18nProvider } from "../../lib/i18n";
import { datasetsRoutes } from "../../routes/datasets";
import type { FollowItem } from "./follow";
import { canFollow, followTrouble, withFollows } from "./follow";

// The Follow switch of a dataset's row menu (Spec 27 section 4.2) on a fake transport: off until the person turns it on, on
// and off through `data follow` and `data unfollow`, and what a followed row says while its feed runs, waits or has no server.

vi.setConfig({ testTimeout: 30_000 });
configure({ asyncUtilTimeout: 5_000 });

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message } });

const row = (id: string, over: Partial<DatasetRow> = {}): DatasetRow =>
  ({
    id, file: `${id}.parquet`, size_bytes: 1000, modified: "2026-12-06T09:00:00Z", fingerprint: "vt1:ab", rows: 10, valid: true, problems: [],
    symbols: ["ALPHA"], interval: "1d", start: "2024-01-01T00:00:00Z", end: "2024-06-30T00:00:00Z", source: "demo", market: "spot",
    refreshable: true, live: false, kind: "venue", venues: [{ source: "demo", market: "spot" }], job: null, state: "downloaded",
    memory_bytes: 1000, cached: false, error: null, market_id: null, broker: null, broker_name: null, type: null, listed: [], ...over,
  }) as DatasetRow;
const DEMO = row("demo");
const IMPORTED = row("mine", { kind: "import", source: null, market: null, venues: [], refreshable: false });
const item = (dataset: string, over: Partial<FollowItem> = {}): FollowItem => ({
  dataset, since: "2026-12-22T00:00:00Z", state: "running", restarts: 0, error: null, next_try: null, ...over,
});

let calls: string[] = [];
let items: FollowItem[] = [];
let refuse: string | null = null;

const transport: Transport = {
  async run(argv) {
    calls.push(argv.join(" "));
    if (argv[1] === "list") return ok({ items: [DEMO, IMPORTED] });
    if (argv[1] !== "follow" && argv[1] !== "unfollow") return fail("not served");
    if (argv[2] !== "--list") {
      if (refuse) return fail(refuse);
      items = argv[1] === "follow" ? [...items, item(argv[2]!, { state: "starting" })] : items.filter((one) => one.dataset !== argv[2]);
    }
    return ok({ running: true, items });
  },
  stream: () => ({ cancel() {}, done: new Promise(() => undefined) }),
};

function open(followed: FollowItem[] = []) {
  calls = [];
  items = followed;
  refuse = null;
  setTransport(transport);
  render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={createMemoryRouter(datasetsRoutes, { initialEntries: ["/research/datasets"] })} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

const line = async (id: string) => (await screen.findByRole("button", { name: `Open ${id}` })).closest("tr") as HTMLElement;
const openMenu = async (id: string) => fireEvent.click(within(await line(id)).getByRole("button", { name: `Actions of ${id}` }));
const followSwitch = () => screen.findByRole("menuitemcheckbox", { name: "Follow" });

afterEach(() => {
  cleanup();
  setTransport(null);
});

describe("the Follow switch of a dataset", () => {
  it("is off until the person turns it on, and only reads the list by itself", async () => {
    open();
    await waitFor(() => expect(calls).toContain("data follow --list"));
    expect(within(await line("demo")).queryByText("Following")).toBeNull();
    await openMenu("demo");
    expect(await followSwitch()).toHaveAttribute("aria-checked", "false");
    expect(calls.filter((call) => call.startsWith("data follow") && call !== "data follow --list")).toEqual([]);
  });

  it("follows on a press, says so on the row, and unfollows on the next", async () => {
    open();
    await waitFor(() => expect(calls).toContain("data follow --list"));
    await openMenu("demo");
    fireEvent.click(await followSwitch());
    expect(await within(await line("demo")).findByText("Following")).toBeInTheDocument();
    expect(calls).toContain("data follow demo");
    await openMenu("demo");
    const on = await followSwitch();
    expect(on).toHaveAttribute("aria-checked", "true");
    fireEvent.click(on);
    await waitFor(async () => expect(within(await line("demo")).queryByText("Following")).toBeNull());
    expect(calls).toContain("data unfollow demo");
  });

  it("stays off and gives the reason when the command refuses", async () => {
    open();
    await waitFor(() => expect(calls).toContain("data follow --list"));
    refuse = "dataset 'demo' comes from the source 'demo', which only loads history.";
    await openMenu("demo");
    fireEvent.click(await followSwitch());
    expect((await screen.findAllByText(/which only loads history/)).length).toBeGreaterThan(0);
    expect(within(await line("demo")).queryByText("Following")).toBeNull();
  });

  it("is not offered for a dataset with no source", async () => {
    open();
    await waitFor(() => expect(calls).toContain("data follow --list"));
    await openMenu("mine");
    expect(await screen.findByRole("menuitem", { name: /^Export/ })).toBeInTheDocument();
    expect(screen.queryByRole("menuitemcheckbox")).toBeNull();
  });

  it("says that no bars arrive while the feed waits to start again", async () => {
    open([item("demo", { state: "waiting", restarts: 2, error: "timed out", next_try: "2026-12-22T00:01:00Z" })]);
    expect(await within(await line("demo")).findByText("Not updating")).toBeInTheDocument();
  });
});

describe("the follow of a row", () => {
  it("gives a reason for every state in which no feed runs", () => {
    expect(followTrouble(item("demo"))).toBeNull();
    expect(followTrouble(item("demo", { state: "starting" }))).toBeNull();
    expect(followTrouble(item("demo", { state: "waiting", error: "timed out" }))).toContain("timed out");
    expect(followTrouble(item("demo", { state: "missing" }))).toContain("not downloaded");
    expect(followTrouble(item("demo", { state: "stopped" }))).toContain("vth serve");
  });

  it("can always be turned off, even when the dataset is gone", () => {
    const gone = row("demo", { state: "not_downloaded", refreshable: false });
    expect(canFollow(gone)).toBe(false);
    const [followed] = withFollows([gone], { running: true, items: [item("demo", { state: "missing" })] });
    expect(canFollow(followed!)).toBe(true);
    expect(withFollows([DEMO], null)).toEqual([DEMO]);
  });
});

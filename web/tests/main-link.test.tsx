import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, MemoryRouter, RouterProvider, type RouteObject } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../src/api/cli";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { routeTableOf } from "../src/components/workspace/routeTable";
import { loadSidebar } from "../src/components/workspace/useSidebar";
import type { JobRow, ShellView } from "../src/design/contract/workspace";
import { Button, Screen } from "../src/design/primitives";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider } from "../src/lib/i18n";
import { areaRoutes } from "../src/routes";
import { formatDate } from "../src/screens/shared/format";
import { fullState, loadingState } from "../src/screens/shared/state";
import { JobsList } from "../src/screens/workspace/JobsList";
import {
  browserSource,
  CHECK_MS,
  RECONNECT_MS,
  REDIAL_MS,
  clockOf,
  linkBackToast,
  linkBanner,
  linkBlocked,
  linkChip,
  linkOf,
  neverReached,
  useMainLinkWatch,
  type DialAnswer,
  type LinkSeen,
  type ShellNode,
} from "../src/screens/workspace/mainLink";
import { sectionsOf } from "../src/screens/workspace/places";
import { WorkspaceView, withMainOnly, type WorkspaceViewProps } from "../src/screens/workspace/WorkspaceView";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";

// The main link in the shell (UX11-25): the chip at the start of the top bar, one watcher that dials the main, the
// banner on every page while the main does not answer (reconnecting for 10 s, then offline as of the last answer), the
// page drawn grey with its actions off and the reason, "Connected again" with Refresh, the skew and revoked states, the
// main-only note in the live and schedules headers, the controls the main refuses hidden on a remote, and the Jobs
// popover as a table. Every text has a Vietnamese entry.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const NOW = new Date("2026-12-20T10:00:00Z");
const at = (seconds: number) => new Date(NOW.getTime() - seconds * 1000).toISOString();
const noop = () => undefined;

function seen(patch: Partial<LinkSeen> = {}): LinkSeen {
  return { last_contact: at(30), down: null, refused: null, ...patch };
}

const SKEW_REMOTE = { side: "remote" as const, remote_version: "0.2.0", main_version: "0.3.1", needs: { min: "0.3.0", max: "0.3.x" } };
const SKEW_MAIN = { side: "main" as const, remote_version: "0.3.1", main_version: "0.2.0", needs: { min: "0.3.0", max: "0.3.x" } };

function nodeOf(role: ShellNode["role"], linkSeen: LinkSeen, nowMs = NOW.getTime()): ShellNode {
  return { role, main_name: "desk", workers: 2, link: linkOf("desk", linkSeen, nowMs) };
}
const DOWN = { since_ms: NOW.getTime() - RECONNECT_MS, tried_at: at(3) };

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  setTransport(null);
});

describe("the link in words", () => {
  it("connected while the main answers, reconnecting for the first 10 s, then offline as of the last answer", () => {
    expect(linkOf("desk", seen(), 0).state).toBe("connected");
    const down = { since_ms: 0, tried_at: at(3) };
    expect(linkOf("desk", seen({ down }), RECONNECT_MS - 1).state).toBe("reconnecting");
    const offline = linkOf("desk", seen({ down }), RECONNECT_MS);
    expect(offline).toMatchObject({ state: "offline", last_contact: at(30), tried_at: at(3) });
    expect(linkOf("desk", seen({ refused: { kind: "skew", skew: SKEW_REMOTE } }), 0)).toMatchObject({ state: "skew", skew: SKEW_REMOTE });
    expect(linkOf("desk", seen({ refused: { kind: "revoked", revoked_at: at(60) } }), 0)).toMatchObject({ state: "revoked", revoked_at: at(60) });
  });

  it("the chip's word and the reason actions are off", () => {
    const offline = nodeOf("remote", seen({ down: DOWN })).link;
    expect(linkChip(nodeOf("remote", seen()).link)).toBeUndefined();
    expect(linkChip(offline)).toBe("offline");
    expect(linkBlocked(nodeOf("remote", seen()).link, "remote")).toBeNull();
    expect(linkBlocked(offline, "remote")).toBe("desk does not answer: nothing can be started, changed or revoked from this remote until it does.");
    expect(linkBlocked(offline, "main")).toBe("desk does not answer: nothing can be started, changed or revoked until it does.");
    expect(linkBlocked(linkOf("desk", seen({ refused: { kind: "skew", skew: SKEW_MAIN } }), 0), "remote")).toBe("Update desk first: its version does not work with this app.");
    expect(linkBlocked(linkOf("desk", seen({ refused: { kind: "skew", skew: SKEW_REMOTE } }), 0), "remote")).toBe("Update this app first: desk refuses its version.");
    expect(linkBlocked(linkOf("desk", seen({ refused: { kind: "revoked", revoked_at: at(60) } }), 0), "remote")).toBe("This computer was revoked: pair it again with a new code first.");
  });

  it("the banner says what is on screen is as of the last answer, what can be done, and never that a job stopped", () => {
    const offline = nodeOf("remote", seen({ down: DOWN })).link;
    const remote = linkBanner(offline, "remote", NOW);
    expect(remote).toMatchObject({ tone: "warning", action: "retry", title: `desk does not answer. You see the last known state as of ${clockOf(at(30))}. Nothing you start now will run.` });
    expect(remote?.text).toMatch(/from a remote nothing can be done until it answers/);
    const console = linkBanner(offline, "main", NOW);
    expect(console?.title).toBe(`desk does not answer. You see the last known state as of ${clockOf(at(30))}.`);
    expect(console?.text).toMatch(/nothing is marked stopped because the main is away/);
    const unnamed = linkBanner(linkOf("the main", seen({ last_contact: null, down: DOWN }), NOW.getTime()), "main", NOW);
    expect(unnamed?.title).toBe("The main does not answer. You see the last known state as of never.");
    expect(linkBanner(nodeOf("remote", seen({ down: { ...DOWN, since_ms: NOW.getTime() } })).link, "remote", NOW)).toMatchObject({ tone: "info", title: "Reconnecting to desk", action: null });
    expect(linkBanner(nodeOf("remote", seen()).link, "remote", NOW)).toBeNull();
  });

  it("skew names the side to update; revoked says when and to pair again", () => {
    const remoteSide = linkBanner(linkOf("desk", seen({ refused: { kind: "skew", skew: SKEW_REMOTE } }), 0), "remote", NOW);
    expect(remoteSide).toMatchObject({ tone: "danger", action: "update", title: "Update this side: this computer's app" });
    expect(remoteSide?.text).toBe("The app runs 0.2.0; desk runs 0.3.1 and accepts remotes 0.3.0 to 0.3.x. Next: update the app on this computer, then open desk again. Nothing was sent.");
    const mainSide = linkBanner(linkOf("desk", seen({ refused: { kind: "skew", skew: SKEW_MAIN } }), 0), "remote", NOW);
    expect(mainSide).toMatchObject({ action: null, title: "Update this side: desk, the main" });
    const revoked = linkBanner(linkOf("desk", seen({ refused: { kind: "revoked", revoked_at: at(60) } }), 0), "remote", NOW);
    expect(revoked).toMatchObject({ tone: "danger", action: "pair", title: `This computer was revoked on ${formatDate(at(60))}. Pair it again with a new code.` });
  });

  it("the toast when the main answers again offers Refresh", () => {
    const refresh = vi.fn();
    const toast = linkBackToast("desk", refresh, noop);
    expect(toast).toMatchObject({ title: "Connected again to desk", actionLabel: "Refresh" });
    toast.onAction();
    expect(refresh).toHaveBeenCalledOnce();
  });

  it("a call that never reached the server is a lost link; a refusal is an answer", () => {
    expect(neverReached(new TypeError("Failed to fetch"))).toBe(true);
    expect(neverReached(new ApiError("FORBIDDEN_COMMAND", "refused"))).toBe(false);
    expect(neverReached(new Error("the gateway failed (502)"))).toBe(false);
  });

  it("the main-only note goes in the headers of the live and schedules pages only", () => {
    const nav = (section: string) => ({ section, view: null, label: `${section} views`, tabs: [] });
    expect(withMainOnly(nav("live")).trailing?.views).toEqual(["live", "accounts", "connectors", "orders", "positions", "logs"]);
    expect(withMainOnly(nav("schedules")).trailing?.views).toEqual(["schedules", "runs"]);
    expect(withMainOnly(nav("agents")).trailing).toBeUndefined();
    const picker = { views: ["runs"], node: null };
    expect(withMainOnly({ ...nav("research"), trailing: picker }).trailing).toBe(picker);
  });
});

describe("the watcher", () => {
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>;
  const step = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
  const DESK: DialAnswer = { kind: "answered", identity: { role: "remote", main_name: "desk", workers: 0 } };

  beforeEach(() => {
    vi.useFakeTimers({ now: NOW, toFake: ["setTimeout", "clearTimeout", "Date"] });
  });

  it("dials at once, every 10 s while the main answers and every 3 s while it does not; Connected again when it answers", async () => {
    let answer: DialAnswer = DESK;
    const dial = vi.fn(async () => answer);
    const { result } = renderHook(() => useMainLinkWatch({ dial }), { wrapper });
    await step(0);
    expect(result.current.node).toMatchObject({ role: "remote", main_name: "desk", link: { state: "connected", last_contact: NOW.toISOString() } });
    expect(dial).toHaveBeenCalledTimes(1);
    await step(CHECK_MS - 1);
    expect(dial).toHaveBeenCalledTimes(1);

    answer = { kind: "down" };
    await step(1);
    expect(result.current.node?.link.state).toBe("reconnecting");
    await step(REDIAL_MS);
    expect(dial).toHaveBeenCalledTimes(3);
    // Each dial sets the next one: the clock moves one redial at a time.
    for (let redial = 0; redial < 3; redial += 1) {
      await step(REDIAL_MS);
    }
    expect(dial).toHaveBeenCalledTimes(6);
    expect(result.current.node?.link).toMatchObject({ state: "offline", last_contact: NOW.toISOString() });
    expect(result.current.back).toBe(false);

    answer = { kind: "answered" };
    await step(REDIAL_MS);
    expect(result.current.node?.link.state).toBe("connected");
    expect(result.current.node?.main_name).toBe("desk");
    expect(result.current.back).toBe(true);
    act(() => result.current.dismissBack());
    expect(result.current.back).toBe(false);
  });

  it("Retry dials now; a read of the shell that never reached the server dials at once", async () => {
    const dial = vi.fn(async (): Promise<DialAnswer> => DESK);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { result } = renderHook(() => useMainLinkWatch({ dial }), { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> });
    await step(0);
    expect(dial).toHaveBeenCalledTimes(1);
    act(() => result.current.retry());
    await step(0);
    expect(dial).toHaveBeenCalledTimes(2);
    await act(() => client.fetchQuery({ queryKey: ["refused"], queryFn: async () => Promise.reject(new ApiError("ERROR", "refused")) }).catch(noop));
    await step(0);
    expect(dial).toHaveBeenCalledTimes(2);
    await act(() => client.fetchQuery({ queryKey: ["silent"], queryFn: async () => Promise.reject(new TypeError("Failed to fetch")) }).catch(noop));
    await step(0);
    expect(dial).toHaveBeenCalledTimes(3);
  });

  it("a main that refuses this app's version or revoked this computer says so until it answers again", async () => {
    let answer: DialAnswer = DESK;
    const { result } = renderHook(() => useMainLinkWatch({ dial: async () => answer }), { wrapper });
    await step(0);
    answer = { kind: "skew", skew: SKEW_REMOTE };
    await step(CHECK_MS);
    expect(result.current.node?.link).toMatchObject({ state: "skew", skew: SKEW_REMOTE });
    answer = { kind: "revoked", revoked_at: at(5) };
    await step(CHECK_MS);
    expect(result.current.node?.link).toMatchObject({ state: "revoked", revoked_at: at(5) });
    answer = DESK;
    await step(CHECK_MS);
    expect(result.current.node?.link.state).toBe("connected");
    expect(result.current.back).toBe(true);
  });

  it("draws no chip until the main has said who looks", async () => {
    const { result } = renderHook(() => useMainLinkWatch({ dial: async () => ({ kind: "answered" }) }), { wrapper });
    await step(0);
    expect(result.current.node).toBeNull();
  });
});

// -- the shell view --------------------------------------------------------------------------------------------------

const sections = sectionsOf(routeTableOf(areaRoutes).views);
const VIEW: ShellView = {
  server: { ok: true, version: "0.3.1" },
  server_name: null,
  jobs: { running: 0, queued: 0 },
  paper: { state: "none", session_id: null },
  live: { live: 1, halted: 0, needs_auth: 0 },
  accounts: [{ key: "fake:one", environment: "SANDBOX", status: "live" }],
  remote: { running: false, devices_active: 0, pending_codes: 0 },
  alerts: { unread: 0, worst: null, newest: null },
  update: null,
  locale: "en",
  theme: "auto",
};

function shellView(node: ShellNode | null, extra: Partial<WorkspaceViewProps> = {}, address = "/live/accounts") {
  return render(
    <I18nProvider>
      <MemoryRouter initialEntries={[address]}>
        <WorkspaceView
          address={address}
          shell={fullState(VIEW, at(30))}
          bots={fullState([], at(30))}
          sections={sections}
          sidebar={loadSidebar()}
          onSidebar={noop}
          narrow={false}
          jobs={fullState<JobRow[]>([], at(30))}
          jobsOpen={false}
          onJobsOpen={noop}
          onCancelJob={noop}
          onHaltAsk={noop}
          dockOpen={false}
          onToggleDock={noop}
          onTheme={noop}
          onOpen={noop}
          onPalette={noop}
          onRetry={noop}
          node={node}
          {...extra}
        >
          <Screen title="Accounts" aside={<Button label="Add account" onPress={noop} />}>
            <Button label="Read again" variant="secondary" onPress={noop} />
            <Button label="Check again" variant="secondary" mainOnly onPress={noop} />
          </Screen>
        </WorkspaceView>
      </MemoryRouter>
    </I18nProvider>,
  );
}

const view = () => document.querySelector<HTMLElement>("[data-stale]");

describe("the shell", () => {
  it("the chip says which machine this is and opens Workers", () => {
    const onOpen = vi.fn();
    shellView(nodeOf("main", seen()), { onOpen });
    const chip = screen.getByRole("link", { name: /This is the main/ });
    expect(chip).toHaveTextContent("Main: desk·2 workers");
    fireEvent.click(chip);
    expect(onOpen).toHaveBeenCalledWith("/workers");
    cleanup();
    shellView(nodeOf("remote", seen()));
    expect(screen.getByRole("link", { name: "Remote of desk" })).toHaveAttribute("title", "A remote of desk: it sees and starts work through the main and holds no accounts, keys or workers.");
    cleanup();
    shellView(null);
    expect(screen.queryByRole("link", { name: /This is the main|Remote of/ })).toBeNull();
  });

  it("while the main answers nothing is grey or off, and the live page says it runs on the main only", () => {
    shellView(nodeOf("remote", seen()));
    expect(view()).toBeNull();
    expect(screen.getByRole("button", { name: "Add account" })).not.toHaveAttribute("aria-disabled");
    expect(screen.getByRole("button", { name: "Halt fake:one" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Runs on the main only" })).toBeInTheDocument();
  });

  it("offline: the banner on every page, the page grey, actions off with the reason, Retry dials", async () => {
    const onLinkRetry = vi.fn();
    shellView(nodeOf("remote", seen({ down: DOWN })), { onLinkRetry });
    expect(screen.getByText(/^desk does not answer\. You see the last known state as of .*\. Nothing you start now will run\.$/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Remote of desk: offline" })).toBeInTheDocument();
    expect(view()).not.toBeNull();
    const add = screen.getByRole("button", { name: "Add account" });
    expect(add).toHaveAttribute("aria-disabled", "true");
    expect(add).toHaveAccessibleDescription("desk does not answer: nothing can be started, changed or revoked from this remote until it does.");
    // The top bar's Halt needs the main too; a read again and the banner's own Retry stay on.
    expect(screen.getByRole("button", { name: "Halt fake:one" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: "Read again" })).not.toHaveAttribute("aria-disabled");
    expect(screen.getByRole("button", { name: "Runs on the main only: nothing can be done now" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onLinkRetry).toHaveBeenCalledOnce();
  });

  it("reconnecting has no button: the shell dials by itself", () => {
    shellView(nodeOf("main", seen({ down: { ...DOWN, since_ms: NOW.getTime() } })));
    expect(screen.getByText("Reconnecting to desk")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Main: desk: reconnecting" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("skew and revoked: the banner names what to do, with Update the app or Pair again", () => {
    const onUpdateApp = vi.fn();
    const onPairAgain = vi.fn();
    shellView(nodeOf("remote", seen({ refused: { kind: "skew", skew: SKEW_REMOTE } })), { onUpdateApp });
    expect(screen.getByText("Update this side: this computer's app")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Remote of desk: update needed" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Update the app" }));
    expect(onUpdateApp).toHaveBeenCalledOnce();
    expect(view()).not.toBeNull();
    cleanup();
    shellView(nodeOf("remote", seen({ refused: { kind: "revoked", revoked_at: at(60) } })), { onPairAgain });
    expect(screen.getByText(`This computer was revoked on ${formatDate(at(60))}. Pair it again with a new code.`)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Remote of desk: revoked" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pair again" }));
    expect(onPairAgain).toHaveBeenCalledOnce();
  });

  it("Connected again, with Refresh, once the main answers", () => {
    const onLinkRefresh = vi.fn();
    const onLinkBackDismiss = vi.fn();
    shellView(nodeOf("remote", seen()), { linkBack: true, onLinkRefresh, onLinkBackDismiss });
    const toasts = within(screen.getByRole("region", { name: "Notices" }));
    expect(toasts.getByText("Connected again to desk")).toBeInTheDocument();
    fireEvent.click(toasts.getByRole("button", { name: /^Refresh/ }));
    expect(onLinkRefresh).toHaveBeenCalledOnce();
    expect(view()).toBeNull();
  });

  it("on a remote the controls the main refuses are not drawn", () => {
    shellView(nodeOf("main", seen()));
    expect(screen.getByRole("button", { name: "Check again" })).toBeInTheDocument();
    cleanup();
    shellView(nodeOf("remote", seen()));
    expect(screen.queryByRole("button", { name: "Check again" })).toBeNull();
    expect(screen.getByRole("button", { name: "Read again" })).toBeInTheDocument();
  });

  it("the research pages have no main-only note", () => {
    shellView(nodeOf("main", seen()), {}, "/research/runs");
    expect(screen.queryByRole("button", { name: /Runs on the main only/ })).toBeNull();
  });
});

describe("the Jobs popover", () => {
  const job = (patch: Partial<JobRow>): JobRow => ({ id: "j1", kind: "backtest", label: "Backtest momo", state: "running", progress: 37, started: at(3600), finished: null, error: null, link: null, ...patch });

  it("is a table of the job, its state, its progress and Cancel or Open", () => {
    const onCancel = vi.fn();
    const onOpen = vi.fn();
    const rows = [job({}), job({ id: "j2", label: "Optimize momo", state: "succeeded", progress: 100, finished: at(60), link: "/research/runs/r_1" }), job({ id: "j3", label: "Download vnx", state: "failed", error: { kind: "ERROR", message: "the source refused" } })];
    render(
      <I18nProvider>
        <JobsList state={fullState(rows, at(0))} fresh={["j1"]} onOpen={onOpen} onCancel={onCancel} onRetry={noop} />
      </I18nProvider>,
    );
    const table = screen.getByRole("table", { name: "Jobs" });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(expect.arrayContaining(["Job", "State", "Action"]));
    expect(within(table).getByText("New · Running")).toBeInTheDocument();
    expect(within(table).getByText("the source refused")).toBeInTheDocument();
    fireEvent.click(within(table).getByRole("button", { name: "Cancel Backtest momo" }));
    expect(onCancel).toHaveBeenCalledWith("j1");
    fireEvent.click(within(table).getByRole("button", { name: "Open Optimize momo" }));
    expect(onOpen).toHaveBeenCalledWith("/research/runs/r_1");
  });

  it("keeps its loading, failed and empty states", () => {
    const onRetry = vi.fn();
    const { rerender } = render(<JobsList state={loadingState()} onOpen={noop} onCancel={noop} onRetry={onRetry} />);
    expect(screen.getByLabelText("Loading jobs")).toBeInTheDocument();
    rerender(<JobsList state={{ ...loadingState<JobRow[]>(), status: "error", error: { code: "ERROR", message: "jobs refused", problems: [], retryable: true, command: null } }} onOpen={noop} onCancel={noop} onRetry={onRetry} />);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledOnce();
    rerender(<JobsList state={fullState<JobRow[]>([], at(0))} onOpen={noop} onCancel={noop} onRetry={onRetry} />);
    expect(screen.getByText("No jobs.")).toBeInTheDocument();
  });
});

// -- the live shell ---------------------------------------------------------------------------------------------------

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
let silent = false;
const transport: Transport = {
  async run(argv) {
    if (silent) {
      throw new TypeError("Failed to fetch");
    }
    const [a, b, c] = argv;
    if (a === "version") return ok({ version: "0.3.1", engine: "x", python: "3" });
    if (a === "nodes" && b === "self") return ok({ role: "main", node_id: "n_desk", name: "desk", version: "0.3.1", workers: 2, mains: 0 });
    if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
    if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [] });
    if (a === "bots" && b === "schedules" && c === "list") return ok({ items: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

/** What `fetch` answers, as much of a Response as the shell reads. */
const json = (status: number, body: unknown) => ({ status, ok: status >= 200 && status < 300, headers: new Headers({ "content-type": "application/json" }), json: async () => body });
const PLUGINS = json(200, { items: [] });
const same = (url: unknown) => String(url).startsWith("/api/v1/plugins-js");

/** The page each address draws: a Screen with an action the main refuses from a remote. */
const pages: RouteObject[] = areaRoutes
  .filter((route) => route.path !== undefined)
  .map((route) => ({
    path: route.path,
    handle: route.handle,
    element: (
      <Screen title={`Title of ${route.path}`} aside={<Button label="Retry import" variant="secondary" mainOnly onPress={noop} />}>
        <p>page {route.path}</p>
      </Screen>
    ),
  }));

function renderShell(initial: string) {
  const router = createMemoryRouter([{ element: <Layout />, children: [...pages, { path: "/workers", element: <p>workers page</p> }] }], { initialEntries: [initial] });
  render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
  return router;
}

describe("the browser's dial", () => {
  beforeEach(() => {
    silent = false;
    setTransport(transport);
  });

  it("a remote stays a remote: when its main goes silent it is down, never taken for the console", async () => {
    let reach = true;
    vi.stubGlobal("fetch", vi.fn(async () => (reach ? json(200, { server: { name: "e2e-main" } }) : Promise.reject(new TypeError("Failed to fetch")))));
    const source = browserSource();
    expect(await source.dial()).toEqual({ kind: "answered", identity: { role: "remote", main_name: "e2e-main", workers: 0 } });
    reach = false;
    expect(await source.dial()).toEqual({ kind: "down" });
  });

  it("a revoked laptop reads DEVICE_REVOKED with when", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(401, { error: { kind: "DEVICE_REVOKED", message: "revoked", details: { revoked_at: at(60) } } })));
    expect(await browserSource().dial()).toEqual({ kind: "revoked", revoked_at: at(60) });
  });

  it("the console asks `/remote/me` once, then dials `nodes self`; a silent server is down", async () => {
    const fetches = vi.fn(async () => json(404, { detail: "Not Found" }));
    vi.stubGlobal("fetch", fetches);
    const source = browserSource();
    expect(await source.dial()).toEqual({ kind: "answered", identity: { role: "main", main_name: "desk", workers: 2 } });
    silent = true;
    expect(await source.dial()).toEqual({ kind: "down" });
    expect(fetches).toHaveBeenCalledTimes(1);
  });
});

describe("the shell on a real router", () => {
  beforeEach(() => {
    localStorage.clear();
    silent = false;
    setTransport(transport);
  });

  it("the main's own console reads `nodes self`: its chip opens Workers, and the live header says main only", async () => {
    const fetches = vi.fn(async (url: unknown) => (same(url) ? PLUGINS : String(url) === "/api/v1/remote/me" ? json(404, { detail: "Not Found" }) : Promise.reject(new Error("no other call"))));
    vi.stubGlobal("fetch", fetches);
    const router = renderShell("/live/accounts");
    const chip = await screen.findByRole("link", { name: /This is the main/ });
    expect(chip).toHaveTextContent("Main: desk·2 workers");
    expect(await screen.findByRole("button", { name: "Runs on the main only" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry import" })).toBeInTheDocument();
    fireEvent.click(chip);
    await waitFor(() => expect(router.state.location.pathname).toBe("/workers"));
    // The console asks `/remote/me` once; after `nodes self` answered it reads only that.
    expect(fetches.mock.calls.map(([url]) => String(url)).filter((url) => !same(url))).toEqual(["/api/v1/remote/me"]);
  });

  it("a laptop paired with the main reads `/remote/me`: Remote of the main, and what the main refuses is hidden", async () => {
    const fetches = vi.fn(async (url: unknown, init?: RequestInit) => {
      if (same(url)) return PLUGINS;
      expect(String(url)).toBe("/api/v1/remote/me");
      expect(init).toMatchObject({ credentials: "same-origin", headers: { "X-Requested-By": "vth-web" } });
      return json(200, { device_id: "d_1", name: "E2E laptop", platform: "laptop", scope: "operator", server: { name: "e2e-main", version: "0.3.1" } });
    });
    vi.stubGlobal("fetch", fetches);
    renderShell("/schedules");
    expect(await screen.findByRole("link", { name: "Remote of e2e-main" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Runs on the main only" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry import" })).toBeNull();
  });

  it("a console whose server stops answering says it is reconnecting and greys the page", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: unknown) => (same(url) ? PLUGINS : json(404, { detail: "Not Found" }))));
    renderShell("/live/accounts");
    await screen.findByRole("link", { name: /This is the main/ });
    silent = true;
    // The next check, at most CHECK_MS away, does not reach the server.
    await waitFor(() => expect(document.querySelector("[data-stale]")).not.toBeNull(), { timeout: 15_000 });
    expect(screen.getByText("Reconnecting to desk")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Main: desk: reconnecting" })).toBeInTheDocument();
  }, 30_000);
});

// -- Vietnamese ------------------------------------------------------------------------------------------------------

const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));
const DATA = /^(desk|fake:one|e2e-main|\d|Title of|page \/|Backtest momo|Optimize momo|Download vnx|the source refused|Read again$)/;

function untranslated(texts: Iterable<string>): string[] {
  return [...new Set(texts)]
    .filter((text) => {
      const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
      return /\p{L}/u.test(rest) && !DATA.test(text) && !(text in CATALOG) && translate(text, "vi") === text;
    })
    .sort();
}

function textsOnScreen(): string[] {
  const found: string[] = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no]")) found.push(text);
  }
  // A label read with its context ("Refresh Connected again to desk") is translated part by part: titles only here.
  for (const element of document.body.querySelectorAll<HTMLElement>("[title]")) {
    if (!element.closest("[translate=no]")) found.push(element.getAttribute("title") ?? "");
  }
  return found.filter((text) => text !== "");
}

describe("Vietnamese", () => {
  it("has an entry for every text of the main link", () => {
    const texts: string[] = [];
    const states: ShellNode[] = [
      nodeOf("main", seen()),
      nodeOf("remote", seen()),
      nodeOf("main", seen({ down: DOWN })),
      nodeOf("remote", seen({ down: DOWN })),
      nodeOf("remote", seen({ down: { ...DOWN, since_ms: NOW.getTime() } })),
      nodeOf("remote", seen({ refused: { kind: "skew", skew: SKEW_REMOTE } })),
      nodeOf("remote", seen({ refused: { kind: "skew", skew: SKEW_MAIN } })),
      nodeOf("remote", seen({ refused: { kind: "revoked", revoked_at: at(60) } })),
    ];
    for (const node of states) {
      shellView(node, { linkBack: true, onLinkRetry: noop, onPairAgain: noop, onUpdateApp: noop });
      texts.push(...textsOnScreen());
      const blocked = linkBlocked(node.link, node.role);
      if (blocked) texts.push(blocked);
      cleanup();
    }
    const rows: JobRow[] = [{ id: "j1", kind: "backtest", label: "Backtest momo", state: "running", progress: 37, started: at(3600), finished: null, error: null, link: null }];
    render(<JobsList state={fullState(rows, at(0))} fresh={["j1"]} onOpen={noop} onCancel={noop} onRetry={noop} />);
    texts.push(...textsOnScreen());
    expect(untranslated(texts)).toEqual([]);
  });
});

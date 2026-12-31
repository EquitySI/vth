import { describe, expect, it } from "vitest";
import { toErrorView } from "../shared/resource";
import {
  canApply,
  changeFlow,
  clockText,
  doneTitle,
  mainLabel,
  needsOf,
  NO_TICKS,
  refusalOf,
  reviewOf,
  reviewTitle,
  secondsLeft,
  stagesOf,
  stopsOf,
  stripText,
  titleOf,
  versionText,
  WORKER_ACCOUNT_LABEL,
  WORKER_LABEL,
  workerLabelOf,
  type ChangeFlow,
  type Review,
} from "./change";
import { prepared, refused, SHA } from "./testing";
import { acceptText, addedText, widenedTitle, type Widened } from "./widened";

const INSTALL = { kind: "js" as const, action: "install" as const, name: "equitysi/yahoo-chart", version: "1.1.0" };
const review = (over: Parameters<typeof prepared>[1] = {}, action: Review["action"] = "install"): Review =>
  reviewOf(prepared({ ...INSTALL, action }, over), action, INSTALL.name);

describe("the review", () => {
  it("reads the hosts, what it sends and the full commit from prepare", () => {
    const one = review();
    expect(one.connect).toEqual(["wss://stream.example.com"]);
    expect(one.sends).toBe("The symbols you chart, to the stream.");
    expect(one.commit).toBe(SHA);
    expect(one.widened).toBeNull();
    expect(mainLabel(one, "official")).toBe("Install yahoo-chart 1.1.0 (3f9a7c1)");
  });
  it("names the update and the roll back by their versions", () => {
    expect(versionText(review({ from_version: "1.0.0" }, "update"))).toBe("1.0.0 to 1.1.0");
    expect(mainLabel(review({ from_version: "1.1.0", to_version: "1.0.0" }, "use"), "official")).toBe("Roll back yahoo-chart to 1.0.0 (3f9a7c1)");
    expect(mainLabel(review({}, "remove"), "official")).toBe("Remove yahoo-chart");
  });
  it("reads the file of a profile and the recipe of a dataset, and null from a server that sends neither", () => {
    const profile = review({ kind: "profile", manifest: { market_id: "tight", file: "tight.yaml", path: "/srv/vth/profiles/tight.yaml", text: "# from\nmarket_id: tight\n" } });
    expect([profile.file, profile.path, profile.text, profile.recipe]).toEqual(["tight.yaml", "/srv/vth/profiles/tight.yaml", "# from\nmarket_id: tight\n", null]);
    const recipe = { requests: [], hosts: [], limits: { requests: 4, symbols: 200 } };
    expect(review({ kind: "dataset", manifest: { recipe, symbols: 35 } })).toMatchObject({ recipe, symbols: 35, path: null, text: null });
    // A group is not counted yet: null, never 0.
    expect(review({ kind: "dataset", manifest: { recipe, symbols: null } }).symbols).toBeNull();
    const older = review({ kind: "profile", manifest: { market_id: "tight", file: "tight.yaml" } });
    expect([older.file, older.path, older.text, older.recipe, older.symbols]).toEqual(["tight.yaml", null, null, null, null]);
  });
  it("names each thing that a removal stops, and says it in general when the server names none", () => {
    const stops = (kind: string, named?: unknown) => stopsOf(review({ kind, stops: named as never }, "remove"));
    expect(stops("connector", [{ kind: "connector", name: "okx" }, { kind: "execution", name: "twap" }, { kind: "source", name: "okx" }])).toEqual([
      "The connector okx",
      "The execution algorithm twap",
      "The data source okx",
    ]);
    expect(stops("js", [{ kind: "tab", name: "Yahoo chart" }])).toEqual(["Its tab Yahoo chart in the left bar"]);
    expect(stops("profile", [{ kind: "market", name: "tight_spot" }])).toEqual(["The market profile tight_spot: a backtest that names it no longer runs"]);
    expect(stops("dataset", [{ kind: "dataset", name: "vn30" }])).toEqual(["The dataset vn30 and its bars: a backtest that reads it no longer runs"]);
    for (const kind of ["js", "profile", "dataset", "connector"]) {
      const general = stops(kind);
      expect(general.length).toBeGreaterThan(0);
      expect(stops(kind, [])).toEqual(general);
      // A kind that this page does not know is of a newer server: it is named with the server's word, never left out.
      expect(stops(kind, [{ kind: "toString", name: "x" }])).toEqual(["Also affected: toString x"]);
    }
    expect(stops("connector")).toEqual(["What it adds to vth: its connector, dataset source, execution algorithms or chat harness", "The package in the Python environment of vth"]);
  });
  it("names what uses the plugin, and what could not be checked", () => {
    const stops = (named: unknown, accounts?: string[]) => stopsOf(review({ kind: "connector", stops: named as never, accounts }, "remove"));
    expect(
      stops([
        { kind: "account", name: "okx:desk" },
        { kind: "alpha", name: "pair" },
        { kind: "bot", name: "ana/pos" },
        { kind: "download", name: "bars" },
        { kind: "follow", name: "bars" },
        { kind: "profile", name: "tight" },
        { kind: "schedule", name: "ana/daily" },
        { kind: "strategy", name: "blend version 2" },
        { kind: "unread", name: "the accounts" },
      ]),
    ).toEqual([
      "The account okx:desk: it becomes unavailable",
      "The alpha pair, which names it",
      "The agent command ana/pos, which uses it",
      "New bars of the dataset bars, which was downloaded from it",
      "The updates of the followed dataset bars",
      "The market profile tight, which extends it",
      "The schedule ana/daily, which uses it",
      "The saved strategy blend version 2, which names it",
      "Could not be checked: the accounts",
    ]);
    // The notice of the accounts names them already.
    expect(stops([{ kind: "account", name: "okx:desk" }, { kind: "connector", name: "okx" }], ["okx:desk"])).toEqual(["The connector okx"]);
  });
  it("names the plugin by its tier in the title, the main button and the result", () => {
    const { name: id, version } = INSTALL;
    for (const [tier, name] of [["official", "yahoo-chart"], ["community", "equitysi/yahoo-chart"], [null, "equitysi/yahoo-chart"]] as const) {
      expect(reviewTitle(review(), tier)).toBe(`Install ${name} 1.1.0`);
      expect(mainLabel(review(), tier)).toBe(`Install ${name} 1.1.0 (3f9a7c1)`);
      expect(titleOf({ action: "update", id, tier, from: "1.0.0", version })).toBe(`Update ${name} 1.0.0 to 1.1.0`);
      expect(doneTitle({ action: "install", id, tier, version })).toBe(`Installed ${name} 1.1.0`);
      expect(doneTitle({ action: "remove", id, tier })).toBe(`Removed ${name}`);
    }
    expect(titleOf({ action: "install", id: "kimnt93.ppo", tier: "community", version: "1.0.0" })).toBe("Install kimnt93/ppo 1.0.0");
  });
});

describe("the worker label", () => {
  const worker = { permissions: ["system.read", "usage.read"], connect: [], sends: "Nothing.", host_api: 4, runtime: "worker" };

  it("labels a worker plugin with no connect, and only that", () => {
    const one = review({ manifest: worker });
    expect(one.runtime).toBe("worker");
    expect(workerLabelOf(one)).toBe("Runs without a page: can read system and usage data and cannot send it anywhere");
    expect(WORKER_LABEL).toBe(workerLabelOf(one));
  });

  it("gives no label to an iframe plugin, a worker that connects out, or a manifest without a runtime", () => {
    expect(review().runtime).toBe("iframe");
    expect(workerLabelOf(review())).toBeNull();
    const iframe = { ...worker, runtime: "iframe" };
    const connects = { ...worker, permissions: ["market.read"], connect: ["https://api.demo-feed.com"] };
    const spelled = { ...worker, runtime: "Worker" };
    expect(workerLabelOf(review({ manifest: iframe }))).toBeNull();
    expect(workerLabelOf(review({ manifest: connects }))).toBeNull();
    expect(workerLabelOf(review({ manifest: spelled }))).toBeNull();
  });

  it("names account data only when the manifest grants broker.read", () => {
    const plain = workerLabelOf(review({ manifest: worker }));
    expect(plain).toContain("can read system and usage data");
    expect(plain).not.toMatch(/account/i);
    const account = workerLabelOf(review({ manifest: { ...worker, permissions: [...worker.permissions, "broker.read"] } }));
    expect(account).toBe("Runs without a page: can read system and usage data and your connected account, read only, and cannot send it anywhere");
    expect(WORKER_ACCOUNT_LABEL).toBe(account);
  });
});

describe("what must be ticked", () => {
  it("needs nothing for a plain install", () => {
    expect(needsOf(review())).toEqual([]);
    expect(canApply(review(), NO_TICKS)).toBe(true);
  });
  it("asks for the box on every single thing that a chat harness adds, and not on empty lists", () => {
    const none = { permissions: [], hosts: [], credentials: [], programs: [], environment: [], reads: [], sends: null };
    const update = (over: object) => review({ from_version: "1.0.0", widened: { ...none, ...over } }, "update");
    expect([update({}).widened, needsOf(update({}))]).toEqual([null, []]);
    for (const over of [{ programs: ["other"] }, { environment: ["OTHER_HOME"] }, { reads: ["~/.demo/settings.json: effort"] }, { sends: { old: "Nothing.", new: "Your words." } }]) {
      expect(needsOf(update(over))).toEqual(["widened"]);
      expect(canApply(update(over), NO_TICKS)).toBe(false);
    }
  });

  it("knows an older server, which sends no lists of a harness, from one that found nothing new", () => {
    const old = { permissions: [], hosts: [] };
    expect(review({ from_version: "1.0.0", widened: old }, "update").harness_compared).toBe(false);
    expect(review({ from_version: "1.0.0", widened: { ...old, programs: [], environment: [] } }, "update").harness_compared).toBe(false);
    expect(review({ from_version: "1.0.0", widened: { ...old, programs: [], environment: [], reads: [] } }, "update").harness_compared).toBe(true);
  });

  it("says in the box and in the title what is new, and nothing else", () => {
    const none: Widened = { permissions: [], hosts: [], credentials: [], programs: [], environment: [], reads: [], sends: null, compared: true };
    const sends = { old: "Nothing.", new: "Your words." };
    const words = (over: Partial<Widened>) => acceptText({ ...none, ...over });
    expect(words({ hosts: ["a.example"] })).toBe("I accept the added permissions and hosts");
    expect(words({ credentials: ["KEY"] })).toBe("I accept the added permissions, hosts and credentials");
    expect(words({ programs: ["a"] })).toBe("I accept the added programs");
    expect(words({ programs: ["a"], reads: ["x: y"] })).toBe("I accept the added programs and fields");
    expect(words({ programs: ["a"], environment: ["B"], reads: ["x: y"], sends })).toBe("I accept the added programs, variables and fields, and the changed text on what is sent");
    expect(words({ sends })).toBe("I accept the changed text on what is sent");
    expect(words({ programs: ["a"], sends, compared: false })).toBe("I accept all that this version asks for");
    expect(addedText({ ...none, programs: ["a"], environment: ["B", "C"], reads: ["x: y"] })).toBe("1 program, 2 variables and 1 field");
    expect(widenedTitle({ ...none, sends })).toBe("This update changes what it says is sent");
    expect(widenedTitle({ ...none, programs: ["a"], sends })).toBe("Widened: this update asks for more");
    expect(widenedTitle({ ...none, sends, compared: false })).toBe("vth cannot compare with the installed version");
  });

  it("needs its own box for a widened update, a yanked version and code that runs", () => {
    const widened = review({ from_version: "1.0.0", widened: { permissions: ["system.read"], hosts: ["https://x.example.com"] } }, "update");
    expect(needsOf(widened)).toEqual(["widened"]);
    expect(canApply(widened, NO_TICKS)).toBe(false);
    expect(canApply(widened, { ...NO_TICKS, widened: true })).toBe(true);

    const all = review({ from_version: "1.0.0", yanked: true, runs_code: true, widened: { permissions: [], hosts: ["https://x.example.com"] } }, "update");
    expect(needsOf(all)).toEqual(["runs_code", "yanked", "widened"]);
    expect(canApply(all, { runs_code: true, yanked: true, widened: false })).toBe(false);
    expect(canApply(all, { runs_code: true, yanked: true, widened: true })).toBe(true);
  });
  it("treats an empty widening as none, and a first install as widening nothing", () => {
    expect(review({ from_version: "1.0.0", widened: { permissions: [], hosts: [] } }, "update").widened).toBeNull();
    expect(review({ widened: { permissions: ["market.read"], hosts: ["wss://stream.example.com"] } }).widened).toBeNull();
  });
});

describe("the clock of a review", () => {
  it("counts down to the second and stops at zero", () => {
    const one = { expires_at: "2026-12-15T09:02:00Z" };
    expect(secondsLeft(one, new Date("2026-12-15T09:00:00Z"))).toBe(120);
    expect(clockText(secondsLeft(one, new Date("2026-12-15T09:00:59.500Z")))).toBe("1:01");
    expect(secondsLeft(one, new Date("2026-12-15T09:05:00Z"))).toBe(0);
  });
});

describe("the modal's steps", () => {
  const start = changeFlow(null, { type: "start", key: "k" });
  const reviewing = changeFlow(start, { type: "prepared", review: review({ yanked: true }) }) as ChangeFlow;

  it("does not apply before every box is ticked", () => {
    expect(changeFlow(reviewing, { type: "apply" })?.phase.step).toBe("review");
    const ticked = changeFlow(reviewing, { type: "tick", need: "yanked", on: true });
    expect(changeFlow(ticked, { type: "apply" })?.phase.step).toBe("applying");
  });
  it("goes from applying to the job, and ignores the job of another change", () => {
    const applying = changeFlow(changeFlow(reviewing, { type: "tick", need: "yanked", on: true }), { type: "apply" });
    const job = { id: "j1", kind: "js" as const, request: { action: "install" as const, id: INSTALL.name, version: "1.1.0" }, state: "running" as const, stage: null, error: null };
    const running = changeFlow(applying, { type: "applied", job });
    expect(running?.phase.step).toBe("job");
    const other = changeFlow(running, { type: "job", job: { ...job, id: "j2", state: "failed" } });
    expect(other?.phase.step === "job" && other.phase.job.state).toBe("running");
  });
  it("maps a refusal of apply to expired, stale, unpaired or forbidden", () => {
    expect(refusalOf(toErrorView(refused("FORBIDDEN", "confirm_expired", "expired")))?.kind).toBe("expired");
    expect(refusalOf(toErrorView(refused("FORBIDDEN", "commit_moved", "moved")))?.kind).toBe("stale");
    expect(refusalOf(toErrorView(refused("FORBIDDEN", "not_ui_session", "no")))?.kind).toBe("unpaired");
    expect(refusalOf(toErrorView(refused("FORBIDDEN", "bad_origin", "no")))?.kind).toBe("forbidden");
    expect(refusalOf(toErrorView(refused("DATA_ERROR", "x", "no")))).toBeNull();
  });
  it("draws the stages of a JS change and the row's strip", () => {
    expect(stagesOf({ state: "running", stage: "stage" }).map((stage) => stage.state)).toEqual(["done", "done", "running", "waiting", "waiting"]);
    expect(stagesOf({ state: "failed", stage: "install" }).map((stage) => stage.state)).toEqual(["done", "done", "done", "failed", "waiting"]);
    const job = { id: "j", kind: "js" as const, request: { action: "update" as const, id: "x/y", version: "2.0.0" }, state: "running" as const, stage: "inspect" as const, error: null };
    expect(stripText(job)).toBe("Updating to 2.0.0, step 2 of 5");
  });
  it("draws the check step of a package install, and none for its removal", () => {
    const install = { id: "j", kind: "python" as const, request: { action: "install" as const, id: "x.y", version: "1.0.0" }, state: "running" as const, stage: "check" as const, error: null };
    expect(stagesOf(install).map((stage) => stage.state)).toEqual(["done", "done", "done", "running", "waiting", "waiting"]);
    expect(stripText(install)).toBe("Installing 1.0.0, step 4 of 6");
    expect(stagesOf({ ...install, request: { action: "remove", id: "x.y", version: null }, stage: "install" })).toHaveLength(5);
  });
});

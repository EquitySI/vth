import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CatalogEntryText, CatalogItem, CatalogListing, ChangePrepared, EntryExecutionProfile, PluginKind, PluginsApi, StoppedItem } from "../src/api/plugins";
import { CATALOG_KINDS, KIND_LABEL, knownKind } from "../src/design/contract/communityCatalog";
import { MARKET_KIND_LABEL, MARKET_KINDS } from "../src/design/contract/marketplace";
import { LanguageProvider } from "../src/i18n";
import { translate } from "../src/i18n/translate";
import { readPluginsAddress, toggledKinds } from "../src/screens/plugins/address";
import { stopsOf } from "../src/screens/plugins/change";
import { Detail } from "../src/screens/plugins/Detail";
import { cliLine, familyOf, isClickable, itemOffer, KIND_HEADING, type InstalledRow } from "../src/screens/plugins/model";
import { Plugins } from "../src/screens/plugins/Plugins";
import { groupPlan, wantedOf, type StarterRow } from "../src/screens/plugins/starter";
import { DNSE, EXEC, fakeApi, item, listing, offers, prepared, TIGHT, VN30, YAHOO } from "../src/screens/plugins/testing";

// The Plugins page with the kinds that came after the first five (FINAL-7609): a chat harness, an execution profile, and a
// kind that this vth does not know, which is listed under its own id and never breaks the list.

// A server of another version answers with kinds this page has no name for: the types of the page do not list them.
const of = (kind: string, over: Partial<CatalogItem>): CatalogItem => item({ permissions: [], cover: null, ...over, kind: kind as CatalogItem["kind"], plugin_kind: kind as CatalogItem["plugin_kind"] });

const release = (version: string) => ({ version, yanked: false, folder: null, commit: "3f9a7c1e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a", built_in: null, installed: false });
const CLAUDE = of("harness", { id: "equitysi.claude-code", name: "claude-code", title: "Claude Code", summary: "Claude Code in the chat.", latest: "1.0.0", versions: [release("1.0.0")] });
const EVEN = of("execution-profile", { id: "equitysi/futures-even", name: "futures-even", title: "Futures, even slices", summary: "Even slices over ten minutes of trading.", latest: "1.0.0", versions: [release("1.0.0")] });
const ORACLE = of("oracle", { id: "kimnt93/oracle", owner: "kimnt93", tier: "community", name: "oracle", title: "An oracle", summary: "Of a kind from a later vth.", latest: "1.0.0", versions: [release("1.0.0")] });

const CLICK = { changes: "click" as const, reason: null, message: null };
const PAIRED = offers({ kinds: { js: CLICK, python: CLICK, profile: CLICK, dataset: CLICK }, ui_session: { paired: true, expires_at: "2099-01-01T00:15:00Z", can_pair: true } });

function Host({ api, starters, installed }: { api: PluginsApi; starters: StarterRow[]; installed: InstalledRow[] }) {
  const location = useLocation();
  const navigate = useNavigate();
  const address = readPluginsAddress(new URLSearchParams(location.search), location.pathname);
  const go = (to: string, options?: { replace?: boolean }) => void navigate(to, options);
  const now = () => "2026-12-30T09:00:00Z";
  return (
    <>
      <Plugins
        api={api}
        now={now}
        copy={vi.fn()}
        starters={async () => starters}
        installed={async () => installed}
        address={address}
        navigate={go}
        detail={
          address.item === null
            ? undefined
            : (context) => (
                <Detail
                  context={context} api={api} id={address.item!} version={address.version} now={now} onBack={() => undefined} onVersion={() => undefined}
                  market={address.page === "market" ? { address, navigate: go, onToggleYanked: () => undefined, onOpen: () => undefined } : undefined}
                />
              )
        }
      />
      <p data-testid="where">{`${location.pathname}${location.search}`}</p>
    </>
  );
}

interface Opened {
  api?: ReturnType<typeof fakeApi>;
  starters?: StarterRow[];
  installed?: InstalledRow[];
  lang?: "en" | "vi";
}

function open(catalog: CatalogListing, at = "/plugins/marketplace", { api = fakeApi({ catalog, offers: PAIRED }), starters = [], installed = [], lang = "en" }: Opened = {}) {
  render(
    <LanguageProvider initial={lang}>
      <MemoryRouter initialEntries={[at]}>
        <Host api={api} starters={starters} installed={installed} />
      </MemoryRouter>
    </LanguageProvider>,
  );
  return api;
}

const card = (title: string) => screen.getByRole("heading", { name: title }).closest("article") as HTMLElement;

afterEach(cleanup);

describe("a catalog with a harness and a line of an unknown kind", () => {
  it("is listed whole: each under the word of its kind, the unknown one under its id with why it cannot be installed", async () => {
    open(listing([YAHOO, DNSE, EXEC, TIGHT, VN30, CLAUDE, ORACLE]));
    expect(await screen.findByText("7 entries")).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(7);
    expect(within(card("Claude Code")).getByText("Chat harness")).toBeInTheDocument();
    expect(within(card("Claude Code")).getByText("Claude Code in the chat.")).toBeInTheDocument();
    const unknown = card("An oracle");
    expect(within(unknown).getByText("oracle", { selector: "[data-kind] *" })).toBeInTheDocument();
    expect(within(unknown).getByText("This vth does not know this kind of plugin and cannot install it.")).toBeInTheDocument();
    expect(within(unknown).queryByRole("button", { name: /Install|Version of/ })).toBeNull();
    expect(within(unknown).queryByText(/^vth plugins install/)).toBeNull();
    expect(within(card("Claude Code")).getByRole("button", { name: "Install claude-code" })).toBeInTheDocument();
  });

  it("opens the detail of the unknown one, with no way to install it, and no change of an address opens a review", async () => {
    const api = open(listing([YAHOO, ORACLE]), "/plugins/marketplace?item=kimnt93/oracle&change=install:kimnt93/oracle@1.0.0");
    expect(await screen.findByRole("heading", { name: "How to install" })).toBeInTheDocument();
    expect(screen.getAllByText("This vth does not know this kind of plugin and cannot install it.").length).toBeGreaterThan(0);
    expect(screen.queryByText(/^vth plugins install/)).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.prepare).not.toHaveBeenCalled();
  });

  it("keeps an installed one in the list, after the kinds the page knows", async () => {
    open(listing([{ ...ORACLE, installed: true, current: "1.0.0" }, { ...CLAUDE, installed: true, current: "1.0.0" }]), "/plugins", { installed: [{ name: "zeta", installed: true, kind: "zeta", version: "2.0.0" }] });
    expect(await screen.findByText("3 installed")).toBeInTheDocument();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows.map((row) => row.querySelector("[data-kind]")?.textContent)).toEqual(["Chat harness", "oracle", "zeta"]);
    for (const row of rows.slice(1)) {
      expect(within(row).getByText("This vth does not know this kind of plugin and cannot install it.")).toBeInTheDocument();
      expect(within(row).queryByRole("button", { name: /Version|More for|Install/ })).toBeNull();
    }
  });

  it("shows the id of a kind as text, cut when it is long, and never as a word of the page", async () => {
    const long = "a-kind-of-a-later-vth-with-a-very-long-id";
    open(listing([of(long, { id: "kimnt93/long", title: "Long" }), of("<b>x</b>", { id: "kimnt93/marked", title: "Marked" })]));
    const chip = within(await screen.findByRole("heading", { name: "Long" }).then(() => card("Long"))).getByTitle(long);
    expect(chip.textContent).toHaveLength(32);
    expect(chip).toHaveAttribute("translate", "no");
    expect(within(card("Marked")).getByText("<b>x</b>")).toBeInTheDocument();
    expect(card("Marked").querySelector("b")).toBeNull();
  });
});

describe("the lines a vth left out", () => {
  it.each([
    [1, "1 entry is of a kind that this vth does not know, so it is not listed. An update of vth shows it."],
    [3, "3 entries are of a kind that this vth does not know, so they are not listed. An update of vth shows them."],
  ])("are counted in one line, with what shows them: %i", async (left_out, line) => {
    open({ ...listing([YAHOO]), left_out });
    expect(await screen.findByText(line)).toBeInTheDocument();
    expect(translate(line, "vi")).not.toBe(line);
    cleanup();
    // Also when it left out every line.
    open({ ...listing([]), left_out });
    expect(await screen.findByText(line)).toBeInTheDocument();
  });

  it("have no line when there are none, or the server does not count them", async () => {
    for (const catalog of [{ ...listing([YAHOO]), left_out: 0 }, listing([YAHOO])]) {
      open(catalog);
      await screen.findByRole("heading", { name: "Yahoo chart" });
      expect(screen.queryByText(/does not know/)).toBeNull();
      cleanup();
    }
  });
});

describe("the words of the kinds", () => {
  const WORDS = ["Market profile", "Connector", "Dataset", "Execution algorithm", "Execution profile", "Chat harness", "Page"];

  it("are one list, in one order, for every place that names them", () => {
    expect(CATALOG_KINDS.map((kind) => KIND_LABEL[kind])).toEqual(WORDS);
    expect(MARKET_KINDS).toBe(CATALOG_KINDS);
    expect(MARKET_KIND_LABEL).toBe(KIND_LABEL);
    expect(CATALOG_KINDS.map((kind) => KIND_HEADING[kind])).toEqual(["Market profiles", "Connectors", "Datasets", "Execution algorithms", "Execution profiles", "Chat harnesses", "Pages"]);
    expect([knownKind("harness"), knownKind("oracle"), knownKind("toString")]).toEqual(["harness", null, null]);
  });

  it("keep a market profile, an execution profile and an execution algorithm apart in Vietnamese too", () => {
    const words = ["Market profile", "Execution algorithm", "Execution profile", "Chat harness"].map((word) => translate(word, "vi"));
    expect(words).toEqual(["Hồ sơ thị trường", "Thuật toán khớp lệnh", "Hồ sơ khớp lệnh", "Harness chat"]);
    expect(translate("Kind: Execution profile", "vi")).toBe("Loại: Hồ sơ khớp lệnh");
  });

  const chips = () => within(screen.getByRole("group", { name: "Kind" })).getAllByRole("button").map((button) => button.textContent);

  it("stand in the filter in that order, the execution profile once the server lists one", async () => {
    open(listing([YAHOO, CLAUDE]));
    await screen.findByText("2 entries");
    expect(chips()).toEqual(["Market profile0", "Connector0", "Dataset0", "Execution algorithm0", "Chat harness1", "Page1"]);
    cleanup();
    open(listing([YAHOO, CLAUDE, EVEN]));
    await screen.findByText("3 entries");
    expect(chips()).toEqual(["Market profile0", "Connector0", "Dataset0", "Execution algorithm0", "Execution profile1", "Chat harness1", "Page1"]);
    fireEvent.click(screen.getByRole("button", { name: /^Execution profile/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/plugins/marketplace?kind=execution-profile");
    expect(screen.getAllByRole("article")).toHaveLength(1);
    // A row shows the summary of the catalog line.
    expect(within(card("Futures, even slices")).getByText("Even slices over ten minutes of trading.")).toBeInTheDocument();
  });

  it("counts all that the filter offers as every kind", () => {
    const offered: PluginKind[] = ["profile", "connector", "dataset", "execution", "harness", "page"];
    expect(toggledKinds(offered.slice(0, 5), "page", offered)).toEqual([]);
    expect(toggledKinds(offered.slice(0, 5), "page")).toEqual(offered);
    expect(toggledKinds([], "harness", offered)).toEqual(["harness"]);
  });

  it("are offered by Create a plugin, whatever the server lists", async () => {
    open(listing([]), "/plugins?create=1");
    const choice = await screen.findByRole("group", { name: "What will you create?" });
    expect(within(choice).getAllByRole("radio").map((radio) => (radio as HTMLInputElement).value)).toEqual(["profile", "execution-profile", "page", "connector", "dataset", "execution", "harness"]);
    for (const word of WORDS) expect(within(choice).getByRole("radio", { name: new RegExp(`^${word}`) })).toBeInTheDocument();
  });
});

describe("a vth from before these kinds", () => {
  it("shows its five kinds: nothing is empty and nothing throws", async () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
    // It names no `plugin_kind`, no `left_out`, no `stops` and no offer for an execution profile.
    const old = [YAHOO, DNSE, EXEC, TIGHT, VN30].map(({ plugin_kind: _none, ...rest }) => rest as CatalogItem);
    open(listing(old));
    expect(await screen.findByText("5 entries")).toBeInTheDocument();
    expect([...document.querySelectorAll("article [data-kind]")].map((chip) => chip.textContent).sort()).toEqual(["Dataset", "Execution algorithm", "Market profile", "Page", "Page"]);
    expect(within(screen.getByRole("group", { name: "Kind" })).queryByRole("button", { name: /^Execution profile/ })).toBeNull();
    expect(screen.queryByText(/does not know/)).toBeNull();
    cleanup();
    open(listing(old.map((one) => ({ ...one, installed: true, current: one.latest }))), "/plugins");
    expect(await screen.findByText("5 installed")).toBeInTheDocument();
    expect(errors).not.toHaveBeenCalled();
    errors.mockRestore();
  });

  it("removes a plugin with the general words, when it names nothing that stops", () => {
    expect(stopsOf({ kind: "python" })[0]).toBe("What it adds to vth: its connector, dataset source, execution algorithms or chat harness");
  });
});

const FACTS = { programs: ["claude"], environment: ["CLAUDE_CONFIG_DIR"], settings: { folder: ".claude", file: "settings.json", fields: ["model", "permissions.allow"] } };
const SENDS = "Your message and the files you name, to Anthropic.";

const harnessReview =
  (over: Partial<ChangePrepared["review"]> = {}, harness: unknown = FACTS) =>
  (request: Parameters<typeof prepared>[0]) =>
    prepared(request, { kind: "python", runs_code: true, distribution: "equitysi.claude-code", manifest: { hosts: [], sends: SENDS, credentials: [], harness: harness as never }, ...over });

describe("the review of a chat harness", () => {
  const review = async (over: Partial<ChangePrepared["review"]> = {}, harness: unknown = FACTS, lang: "en" | "vi" = "en") => {
    open(listing([CLAUDE]), "/plugins/marketplace?change=install:equitysi.claude-code@1.0.0", { api: fakeApi({ catalog: listing([CLAUDE]), offers: PAIRED, review: harnessReview(over, harness) }), lang });
    return within(await screen.findByRole("dialog"));
  };

  it("says from the server's answer what it starts, what it reads, what is sent to whom, the version and the commit", async () => {
    const dialog = await review();
    expect(await dialog.findByRole("heading", { name: "The program it starts" })).toBeInTheDocument();
    expect(dialog.getByText("claude")).toBeInTheDocument();
    expect(dialog.getByText("It runs on this PC with your rights: it can do here what you can do. The plugin does not install it and signs in nowhere.")).toBeInTheDocument();
    expect(dialog.getByText("~/.claude/settings.json")).toBeInTheDocument();
    for (const name of ["model", "permissions.allow", "CLAUDE_CONFIG_DIR", SENDS, "Chat harness", "1.0.0", "3f9a7c1e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a"]) expect(dialog.getByText(name)).toBeInTheDocument();
    expect(dialog.getByRole("heading", { name: "What the program sends, and to whom" })).toBeInTheDocument();
    expect(dialog.getByText("The program makes its own connections. This list does not name them.")).toBeInTheDocument();
    // The yes is still the person's: the box first, then the one button.
    expect(dialog.getByRole("button", { name: /^Install claude-code 1\.0\.0/ })).toBeDisabled();
  });

  it("says so when it reads no settings, names no program or does not say what it sends", async () => {
    const dialog = await review({ manifest: { hosts: [], sends: "", harness: { programs: [] } } });
    expect(await dialog.findByText("The package did not say which program it starts.")).toBeInTheDocument();
    expect(dialog.getByText("It reads no settings of the program.")).toBeInTheDocument();
    expect(dialog.getByText("The package did not say what it sends, or to whom.")).toBeInTheDocument();
    expect(dialog.queryByRole("heading", { name: "The variables it sets for the program" })).toBeNull();
  });

  it("says on an update from an older server that programs and settings are not compared, and nothing of it on a first install", async () => {
    const line = "vth does not say which programs, settings fields or variables are new in this version. Read all of them here.";
    const update = await review({ from_version: "0.9.0" });
    expect(await update.findByText(line)).toBeInTheDocument();
    cleanup();
    const first = await review();
    await first.findByText("claude");
    expect(first.queryByText(line)).toBeNull();
  });

  describe("on an update, from a server that compares", () => {
    const NONE = { permissions: [], hosts: [], credentials: [], programs: [], environment: [], reads: [], sends: null };
    const line = "vth does not say which programs, settings fields or variables are new in this version. Read all of them here.";
    const update = async (widened: object, over: Partial<ChangePrepared["review"]> = {}, harness: unknown = FACTS, lang: "en" | "vi" = "en") => {
      const dialog = await review({ from_version: "0.9.0", compared: true, widened: { ...NONE, ...widened }, ...over }, harness, lang);
      await dialog.findByText("~/.claude/settings.json");
      expect(dialog.queryByText(line)).toBeNull();
      return dialog;
    };
    const card = (dialog: Awaited<ReturnType<typeof review>>, title: string) => dialog.getByText(title).parentElement!.parentElement!;

    it("names each new program, variable and field, shows both texts on what is sent, and needs the tick", async () => {
      const dialog = await update({ programs: ["node"], environment: ["CLAUDE_HOME"], reads: ["~/.claude/settings.json: hooks", "~/.claude/models.json: model"], sends: { old: "Nothing.", new: SENDS } });
      const box = card(dialog, "Widened: this update asks for more");
      expect(box).toHaveTextContent("1.0.0 adds 1 program, 1 variable and 2 fields that 0.9.0 does not have.");
      for (const text of ["node", "CLAUDE_HOME", "~/.claude/settings.json: hooks", "~/.claude/models.json: model", "Nothing.", SENDS]) expect(within(box).getByText(text)).toBeInTheDocument();
      expect(box.textContent!.indexOf("Nothing.")).toBeLessThan(box.textContent!.indexOf(SENDS));
      expect(within(box).queryByText("CLAUDE_CONFIG_DIR")).toBeNull();
      const main = dialog.getByRole("button", { name: /^(Install|Update) claude-code/ });
      fireEvent.click(dialog.getByRole("checkbox", { name: "I understand this package runs code on this computer with my rights" }));
      expect(main).toBeDisabled();
      fireEvent.click(dialog.getByRole("checkbox", { name: "I accept the added programs, variables and fields, and the changed text on what is sent" }));
      expect(main).toBeEnabled();
    });

    it("says nothing of a widening when nothing is new", async () => {
      const dialog = await update({});
      expect(dialog.queryByText(/Widened|cannot compare/)).toBeNull();
      expect(dialog.getAllByRole("checkbox")).toHaveLength(1);
    });

    it("asks for the tick on a changed text alone, which adds nothing", async () => {
      const dialog = await update({ sends: { old: "", new: SENDS } });
      const box = card(dialog, "This update changes what it says is sent");
      expect(box.textContent).not.toMatch(/\badds\b|Widened/);
      expect(dialog.getByRole("checkbox", { name: "I accept the changed text on what is sent" })).not.toBeChecked();
    });

    it("lists all when the installed manifest cannot be read, and calls none of it new", async () => {
      const dialog = await update({ programs: ["claude"], environment: ["CLAUDE_CONFIG_DIR"], reads: ["~/.claude/settings.json: model"], sends: { old: null, new: SENDS } }, { compared: false });
      const box = card(dialog, "vth cannot compare with the installed version");
      for (const text of ["claude", "CLAUDE_CONFIG_DIR", "~/.claude/settings.json: model", SENDS]) expect(within(box).getByText(text)).toBeInTheDocument();
      expect(box.textContent).not.toMatch(/Widened|\badds?\b|added|\bnew\b|What the installed version says is sent/);
      expect(dialog.getByRole("checkbox", { name: "I accept all that this version asks for" })).toBeInTheDocument();
    });

    it("shows the second file that is read, and a stranger's names as text", async () => {
      const bad = "<img src=x onerror=alert(1)>";
      const dialog = await update({ programs: [bad], sends: { old: "Nothing.", new: bad } }, {}, { ...FACTS, models_file: { folder: ".claude", file: "models.json", fields: ["id"] } });
      expect(dialog.getByRole("heading", { name: "The program's list of models it reads" })).toBeInTheDocument();
      expect(dialog.getByText("~/.claude/models.json")).toBeInTheDocument();
      expect(dialog.getAllByText(bad)).toHaveLength(2);
      expect(document.querySelector("img")).toBeNull();
    });

    it("is in Vietnamese", async () => {
      const dialog = await update({ programs: ["node"], reads: ["~/.claude/settings.json: hooks"], sends: { old: "Nothing.", new: SENDS } }, {}, FACTS, "vi");
      for (const text of ["Khởi động trên PC này, với quyền của bạn:", "Đọc, mỗi tệp cùng trường của nó:", "Phiên bản đã cài nói những gì được gửi", "Phiên bản này nói những gì được gửi"]) expect(dialog.getByText(text)).toBeInTheDocument();
      expect(dialog.getByRole("checkbox", { name: "Tôi chấp nhận các chương trình và trường được thêm, và lời đã đổi về những gì được gửi" })).toBeInTheDocument();
      expect(dialog.getByText(/1 chương trình và 1 trường/)).toBeInTheDocument();
    });
  });

  it("shows words of the author as text", async () => {
    const dialog = await review({ manifest: { hosts: [], sends: "<img src=x onerror=alert(1)>", harness: { programs: ["claude"] } } });
    expect(await dialog.findByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });

  it("is in Vietnamese, but for the names", async () => {
    const dialog = await review({}, FACTS, "vi");
    for (const line of ["Chương trình nó khởi động", "Các cài đặt nó đọc", "Các biến nó đặt cho chương trình", "Chương trình gửi gì, và gửi cho ai", "Harness chat"]) expect(await dialog.findByText(line)).toBeInTheDocument();
    expect(dialog.getByText("claude")).toBeInTheDocument();
  });
});

describe("the removal of a chat harness", () => {
  const here = { ...CLAUDE, installed: true, current: "1.0.0" };
  const remove = async (stops: StoppedItem[]) => {
    const api = fakeApi({ catalog: listing([here]), offers: PAIRED, review: (request) => prepared(request, { kind: "python", stops }) });
    open(listing([here]), "/plugins/marketplace?change=remove:equitysi.claude-code", { api });
    const dialog = within(await screen.findByRole("dialog"));
    await dialog.findByRole("heading", { name: "What stops working" });
    return dialog;
  };

  it("names the bots, the schedules, the chats and the default that use it, two chats of one title both", async () => {
    const dialog = await remove([
      { kind: "agent", name: "scout" },
      { kind: "bot", name: "scout/report" },
      { kind: "chat", name: "Morning notes" },
      { kind: "chat", name: "Morning notes" },
      { kind: "default", name: "claude" },
      { kind: "harness", name: "claude" },
      { kind: "schedule", name: "scout/daily" },
      { kind: "unread", name: "the chats" },
    ]);
    const lines = ["The agent scout, which chats with it", "The agent command scout/report, which uses it", "The saved chat default, which is claude", "The chat harness claude", "The schedule scout/daily, which uses it", "Could not be checked: the chats"];
    for (const line of lines) {
      expect(dialog.getByText(line)).toBeInTheDocument();
      expect(translate(line, "vi")).not.toBe(line);
    }
    expect(dialog.getAllByText("The chat Morning notes, which it answers: its messages stay")).toHaveLength(2);
    expect(dialog.queryByText(/^What it adds to vth/)).toBeNull();
  });

  it("names a thing of a kind that the page does not know with the server's word", async () => {
    const dialog = await remove([{ kind: "notebook" as StoppedItem["kind"], name: "week 1" }]);
    expect(dialog.getByText("Also affected: notebook week 1")).toBeInTheDocument();
  });

  it("says when the server's list is full, for there may be more", async () => {
    const dialog = await remove(Array.from({ length: 50 }, (_, at) => ({ kind: "chat" as const, name: `Chat ${at}` })));
    expect(dialog.getByText("The PC names at most 50: there may be more.")).toBeInTheDocument();
  });
});

describe("the starter group Chat", () => {
  const CODEX = of("harness", { id: "equitysi.codex", name: "codex", title: "Codex", latest: "1.0.0", versions: [release("1.0.0")] });
  const PI = of("harness", { id: "kimnt93.pi", owner: "kimnt93", tier: "community", name: "pi", title: "Pi", latest: "1.0.0", versions: [release("1.0.0")] });
  const rows = (...found: string[]): StarterRow[] => ["equitysi/claude-code", "equitysi/codex", "kimnt93/pi"].map((plugin) => ({ plugin, group: "chat", line: "x", program_found: found.includes(plugin) }));
  const all = listing([CLAUDE, CODEX, PI, YAHOO]);

  it("installs what the command does: the harnesses of the programs found here, else the official ones", () => {
    expect(wantedOf(rows("kimnt93/pi"), "chat").map((row) => row.plugin)).toEqual(["kimnt93/pi"]);
    expect(wantedOf(rows(), "chat").map((row) => row.plugin)).toEqual(["equitysi/claude-code", "equitysi/codex"]);
    expect(groupPlan(rows("equitysi/codex", "kimnt93/pi"), all.entries, "chat").items).toEqual([CODEX, PI]);
  });

  const menu = async () => {
    fireEvent.click(await screen.findByRole("button", { name: "Starter plugins" }));
    return screen.getAllByRole("menuitem");
  };

  it("stands beside the other groups, says which programs were found, and opens the review of the first", async () => {
    const api = open(all, "/plugins?kind=harness", { starters: rows("equitysi/codex", "kimnt93/pi") });
    await screen.findByText("No chat harness is installed");
    const items = await menu();
    expect(items).toHaveLength(5);
    expect(items[4]).toHaveTextContent("ChatPrograms found on this PC: Codex, Pi");
    fireEvent.click(items[4]!);
    await screen.findByRole("dialog");
    expect(api.prepare).toHaveBeenCalledWith(expect.objectContaining({ kind: "python", action: "install", name: "equitysi.codex" }), expect.anything());
    expect(api.apply).not.toHaveBeenCalled();
  });

  it("says that no program was found, and nothing of it from a vth without the group", async () => {
    open(all, "/plugins?kind=harness", { starters: rows() });
    await screen.findByText("No chat harness is installed");
    expect((await menu())[4]).toHaveTextContent("No program of a chat harness was found on this PC");
    cleanup();
    open(all, "/plugins?kind=harness", { starters: [{ plugin: "equitysi/okx", group: "crypto" }] });
    await screen.findByText("No chat harness is installed");
    expect((await menu())[4]?.textContent).toBe("Chat");
  });

  it("does not say that all is here when only the harnesses of the programs found are", async () => {
    const codex = { ...CODEX, installed: true, current: "1.0.0" };
    open(listing([CLAUDE, codex, PI]), "/plugins", { starters: rows("equitysi/codex") });
    await screen.findByText("1 installed");
    fireEvent.click((await menu())[4]!);
    expect(await screen.findByText("The harness of every program found on this PC is installed. The Marketplace lists the others.")).toBeInTheDocument();
    expect(screen.queryByText("All its plugins are here.")).toBeNull();
  });
});

describe("an execution profile", () => {
  const RULES: EntryExecutionProfile = {
    file: { schema: "vt.exec.profile.v1", id: "futures-even" },
    rules: [
      { field: "timing.latest_end", kind: "hard", text: "The order ends after 14 minutes of trading at the latest." },
      { field: "timing.window", kind: "aim", text: "The order is planned over 10 minutes of trading." },
    ],
  };
  const detail = (extra: Partial<CatalogEntryText>, lang: "en" | "vi" = "en") => {
    const api = fakeApi({ catalog: listing([EVEN]), offers: PAIRED });
    api.entry.mockResolvedValue({ id: EVEN.id, kind: "execution-profile", title: EVEN.title, description: null, changelog: null, cover: null, screenshots: [], ...extra } as never);
    open(listing([EVEN]), "/plugins/marketplace?item=equitysi/futures-even", { api, lang });
  };

  it("shows its rules as a table, each marked hard or aim in words", async () => {
    detail({ execution_profile: RULES });
    const table = await screen.findByRole("table", { name: "Rules of futures-even" });
    const rows = within(table).getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent));
    expect(rows).toEqual([
      ["timing.latest_end", "The order ends after 14 minutes of trading at the latest.", "Hard"],
      ["timing.window", "The order is planned over 10 minutes of trading.", "Aim"],
    ]);
    expect(screen.queryByText("The rules cannot be read here.")).toBeNull();
  });

  it("never takes a mark it does not know for one of the two", async () => {
    detail({ execution_profile: { file: {}, rules: [{ field: "x", kind: "soft" as "aim", text: "y" }] } });
    const table = await screen.findByRole("table", { name: "Rules of futures-even" });
    expect(within(table).getByText("soft")).toBeInTheDocument();
    expect(within(table).queryByText(/^(Hard|Aim)$/)).toBeNull();
  });

  it.each([
    ["null", { execution_profile: null }],
    ["missing, from a vth that cannot read them", {}],
  ])("says that the rules cannot be read here when the key is %s", async (_what, extra) => {
    detail(extra);
    expect(await screen.findByText("The rules cannot be read here.")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: /^Rules/ })).toBeNull();
    cleanup();
    detail(extra, "vi");
    expect(await screen.findByText("Không đọc được quy tắc ở đây.")).toBeInTheDocument();
  });

  it("is changed as a market profile is, by its own name in the change API, with no code and no restart", async () => {
    expect(familyOf(EVEN.kind)).toBe("execution-profile");
    expect(cliLine(EVEN, "1.0.0")).toBe("vth plugins install equitysi/futures-even --version 1.0.0");
    expect(isClickable(itemOffer(PAIRED, EVEN))).toBe(true);
    const terminal = { changes: "terminal" as const, reason: "no_terminal", message: null };
    expect(itemOffer(offers({ kinds: { ...PAIRED.kinds, "execution-profile": terminal } }), EVEN).state).toBe("command");
    const api = fakeApi({ catalog: listing([EVEN]), offers: PAIRED, review: (request) => prepared(request, { kind: "execution-profile", manifest: { file: "1.0.0.yaml", text: "schema: vt.exec.profile.v1\n" } }) });
    open(listing([EVEN]), "/plugins/marketplace?change=install:equitysi/futures-even@1.0.0", { api });
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("No code runs")).toBeInTheDocument();
    expect(dialog.getByText("1.0.0.yaml")).toBeInTheDocument();
    expect(dialog.queryByText(/Market|sessions, lot size/)).toBeNull();
    expect(dialog.queryByRole("heading", { name: "Sends" })).toBeNull();
    expect(api.prepare).toHaveBeenCalledWith(expect.objectContaining({ kind: "execution-profile" }), expect.anything());
  });

  it("says of a removal that the next order is refused, and asks for no restart", async () => {
    const here = { ...EVEN, installed: true, current: "1.0.0" };
    const api = fakeApi({ catalog: listing([here]), offers: PAIRED, review: (request) => prepared(request, { kind: "execution-profile", stops: [{ kind: "account", name: "okx:main" }, { kind: "strategy", name: "pair" }] }) });
    open(listing([here]), "/plugins/marketplace?change=remove:equitysi/futures-even", { api });
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("The account okx:main, which follows it: its next order is refused")).toBeInTheDocument();
    expect(dialog.getByText("The saved strategy pair, which follows it: its next order is refused")).toBeInTheDocument();
    expect(dialog.queryByText(/^Restart/)).toBeNull();
  });
});

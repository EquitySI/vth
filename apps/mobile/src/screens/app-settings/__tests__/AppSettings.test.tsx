import { Platform } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import * as Clipboard from "expo-clipboard";
import * as IntentLauncher from "expo-intent-launcher";
import * as Linking from "expo-linking";
import { CommandError, RemoteError } from "../../../api/errors";
import type { Transport } from "../../../api/transport";
import * as provider from "../../../connection/provider";
import { DEFAULT_PREFS, type AppPrefs } from "../../../design/contract/appPrefs";
import { renderIn, wrap } from "../../../design/primitives/__tests__/harness";
import { AppPrefsProvider } from "../../shared/appPrefs";
import { AppSettings } from "../AppSettings";
import type { SettingsPageId } from "../pages";

// Settings over a computer that answers as the test says: the updates, the diagnostics and the choices for new chats.

jest.mock("expo-clipboard", () => ({ setStringAsync: jest.fn().mockResolvedValue(true) }));
jest.mock("expo-linking", () => ({ openURL: jest.fn() }));
jest.mock("expo-application", () => ({ nativeApplicationVersion: "0.1.0" }));
jest.mock("expo-constants", () => ({ __esModule: true, default: { executionEnvironment: "standalone", expoConfig: { version: "0.1.0" } } }));
jest.mock("expo-intent-launcher", () => ({ startActivityAsync: jest.fn().mockResolvedValue({ resultCode: 0 }) }));
const mockApkDigest = jest.fn();
jest.mock("expo-file-system", () => ({
  File: class {
    static downloadFileAsync() {
      return Promise.resolve({ contentUri: "content://vt/apk", digest: mockApkDigest, delete: jest.fn() });
    }
  },
  Paths: { cache: "file:///cache" },
}));
const mockOta = { isEnabled: false, checkForUpdateAsync: jest.fn(), fetchUpdateAsync: jest.fn(), reloadAsync: jest.fn() };
jest.mock("expo-updates", () => mockOta);
jest.mock("../../../connection/provider", () => ({ ...jest.requireActual("../../../connection/provider"), useConnection: jest.fn() }));

type Answers = Record<string, unknown>;
type Fake = Transport & { run: jest.Mock; stream: jest.Mock };

const answer = (answers: Answers, words: string): unknown => {
  const found = Object.keys(answers).find((start) => words.startsWith(start));
  if (found === undefined) {
    throw new Error(`no answer for ${words}`);
  }
  const value = answers[found];
  return typeof value === "function" ? (value as () => unknown)() : value;
};
const computerWith = (answers: Answers): Fake => ({
  run: jest.fn(async (argv: string[]) => ({ ok: true, schema: "", data: await answer({ version: { version: "0.3.0", engine: "0.3.0", python: "3.12.3" }, ...answers }, argv.join(" ")) })),
  stream: jest.fn(),
});

const paired = (id: string, host: string) => ({ id, name: id, named: null, scheme: "http" as const, host, port: 8765, link: { state: "connected", me: null }, seen: null, pinned: false, unread: false, work: null, serverName: id, serverVersion: "0.3.0", pairedAt: "2026-11-22T04:30:00.000Z", revokedAt: null });
const pairing = { scheme: "http", host: "10.0.0.1", port: 8765, deviceId: "d_desk", deviceName: "Pixel 8", serverName: "desk", serverVersion: "0.3.0", homeLabel: "trading", pairedAt: "2026-11-22T04:30:00.000Z" };
const open = jest.fn();

function connect(transport: Transport | null, more: Record<string, unknown> = {}) {
  (provider.useConnection as jest.Mock).mockReturnValue({
    state: "connected",
    pairing,
    server: { name: "desk", version: "0.3.0", home_label: "trading" },
    meResponse: null,
    error: null,
    recentErrors: [],
    transport,
    computer: "d_desk",
    computers: [paired("d_desk", "10.0.0.1")],
    opening: null,
    open,
    retry: jest.fn(),
    ...more,
  });
}

const navigate = jest.fn();
const change = jest.fn();
const page = (id: SettingsPageId | null, prefs: Partial<AppPrefs> = {}) => (
  <AppPrefsProvider value={{ prefs: { ...DEFAULT_PREFS, ...prefs }, change, reset: jest.fn() }}>
    <AppSettings page={id} navigate={navigate} />
  </AppPrefsProvider>
);
const draw = (id: SettingsPageId | null, prefs?: Partial<AppPrefs>) => renderIn(page(id, prefs));
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const press = async (name: string | RegExp) => fireEvent.press(button(name));
const sent = (fake: Fake, start: string) => fake.run.mock.calls.filter(([argv]) => (argv as string[]).join(" ").startsWith(start));

beforeEach(() => {
  jest.clearAllMocks();
  mockOta.isEnabled = false;
  (Linking.openURL as jest.Mock).mockResolvedValue(true);
});
afterEach(async () => {
  await cleanup();
});

it("asks nothing of the computer for the list and the pages that need nothing", async () => {
  const pc = computerWith({});
  connect(pc);
  for (const id of [null, "appearance", "tabs", "feed", "agent-view", "voice", "notifications", "example-fund"] as const) {
    await draw(id);
    await cleanup();
  }
  expect(pc.run).not.toHaveBeenCalled();
  expect(pc.stream).not.toHaveBeenCalled();
});

describe("the update of the computer", () => {
  const found = { current_version: "0.3.0", latest_version: "0.4.0", update_available: true, install_mode: "pip_wheel", release_url: null, published_at: null, notes: "Faster server" };
  const installed = { updated: true, version: "0.4.0", restart_required: true, install_mode: "pip_wheel", message: "Installed 0.4.0." };

  /** An install that the test drives by hand. */
  function installOn(pc: Fake) {
    let emit: (event: Record<string, unknown>) => void = () => undefined;
    let finish!: (envelope: unknown) => void;
    let fail!: (error: unknown) => void;
    const cancel = jest.fn();
    const done = new Promise((resolve, reject) => {
      finish = resolve;
      fail = reject;
    });
    pc.stream.mockImplementation((_argv: string[], onEvent: typeof emit) => {
      emit = onEvent;
      return { callId: Promise.resolve("c_1"), cancel, done };
    });
    return {
      cancel,
      emit: (event: Record<string, unknown>) => act(async () => emit(event)),
      finish: (data: unknown) => act(async () => finish({ ok: true, schema: "", data })),
      fail: (error: unknown) => act(async () => fail(error)),
    };
  }
  /** Checks, opens the question and answers it. */
  async function install() {
    await press("Check for updates");
    await press("Install 0.4.0");
    await fireEvent.press(screen.getAllByRole("button", { name: "Install 0.4.0" }).at(-1)!);
  }

  it("asks for the versions only, until the person asks for a check", async () => {
    const outside = jest.spyOn(global, "fetch");
    const pc = computerWith({});
    connect(pc);
    await draw("about");
    expect(await screen.findByText("3.12.3")).toBeTruthy();
    expect(pc.run.mock.calls.map(([argv]) => argv)).toEqual([["version"]]);
    expect(outside).not.toHaveBeenCalled();
    outside.mockRestore();
  });

  it("checks, asks, and installs once with its progress", async () => {
    const pc = computerWith({ "update check": found });
    const run = installOn(pc);
    connect(pc);
    await draw("about");
    await press("Check for updates");
    expect(sent(pc, "update")).toEqual([[["update", "check", "--force"], { timeoutMs: 60000 }]]);
    expect(screen.getByText("Faster server")).toBeTruthy();

    await press("Install 0.4.0");
    expect(pc.stream).not.toHaveBeenCalled();
    const confirm = screen.getAllByRole("button", { name: "Install 0.4.0" }).at(-1)!;
    await fireEvent.press(confirm);
    await fireEvent.press(confirm);
    expect(pc.stream.mock.calls.map(([argv]) => argv)).toEqual([["update", "install", "--force", "--ndjson"]]);
    expect(screen.getByText("Starting the install...")).toBeTruthy();

    await run.emit({ event: "progress", stage: "downloading", percent: 37.4, label: "a.whl" });
    expect(screen.getByText("Downloading (37 %)")).toBeTruthy();
    await run.finish(installed);
    expect(screen.getByText("Vector Trading 0.4.0 is on the computer. Restart vth to run the new version.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(pc.stream).toHaveBeenCalledTimes(1);
  });

  it("installs nothing when the question is cancelled", async () => {
    const pc = computerWith({ "update check": found });
    connect(pc);
    await draw("about");
    await press("Check for updates");
    await press("Install 0.4.0");
    await press("Cancel");
    expect(screen.queryByText("Install 0.4.0?")).toBeNull();
    expect(pc.stream).not.toHaveBeenCalled();
  });

  it("does not send an install again whose connection was lost, and says that nobody knows", async () => {
    const pc = computerWith({ "update check": found });
    const run = installOn(pc);
    connect(pc);
    await draw("about");
    await install();
    await run.fail(new RemoteError("NETWORK", "socket closed"));
    expect(screen.getByText("The install is not confirmed")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(button("Check again")).toBeEnabled();
    expect(pc.stream).toHaveBeenCalledTimes(1);
  });

  it("keeps a running install while the connection drops and comes back", async () => {
    const pc = computerWith({ "update check": found });
    const run = installOn(pc);
    connect(pc);
    const view = await draw("about");
    await install();
    connect(pc, { state: "reconnecting" });
    await view.rerender(wrap(page("about")));
    expect(screen.getByText("Starting the install...")).toBeTruthy();
    await run.finish(installed);
    expect(screen.getByText("Update installed")).toBeTruthy();
    expect(button("Check again")).toBeDisabled();
    expect(run.cancel).not.toHaveBeenCalled();
  });

  it("forgets what one computer found when the app turns to another, also when the check ends later", async () => {
    let answerLate!: (data: unknown) => void;
    const pc = computerWith({ "update check": () => new Promise((resolve) => (answerLate = resolve)) });
    const other = computerWith({});
    connect(pc);
    const view = await draw("about");
    await press("Check for updates");
    connect(other, { computer: "d_lab", pairing: { ...pairing, deviceId: "d_lab" } });
    await view.rerender(wrap(page("about")));
    await act(async () => answerLate(found));
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(button("Check for updates")).toBeEnabled();
    expect(other.stream).not.toHaveBeenCalled();
    expect(pc.stream).not.toHaveBeenCalled();
  });

  it.each([
    ["does not let a phone update it", new RemoteError("FORBIDDEN_COMMAND", "Forbidden command", 403), "This computer lets no phone update it. Update it there."],
    ["does not know the command", new CommandError("USAGE", "unknown command: update"), "This computer lets no phone update it. Update it there."],
    ["does not answer", new RemoteError("TIMEOUT", "too long"), "The computer did not answer. Check the connection and try again."],
  ])("explains a computer that %s", async (_name, error, text) => {
    const pc = computerWith({
      "update check": () => {
        throw error;
      },
    });
    connect(pc);
    await draw("about");
    await press("Check for updates");
    expect(screen.getByText(text)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
  });
});

describe("the update of the app", () => {
  const download = "https://github.com/EquitySI/vth-oss/releases/download/v0.2.0";
  const pageUrl = "https://github.com/EquitySI/vth-oss/releases/tag/v0.2.0";
  const digest = "d".repeat(64);
  const release = JSON.stringify({
    tag_name: "v0.2.0",
    html_url: pageUrl,
    body: "Phone fixes",
    assets: ["vectortrading-android-apk.apk", "SHA256SUMS-mobile.txt"].map((name) => ({ name, browser_download_url: `${download}/${name}` })),
  });
  const reply = (body: string, status = 200) => ({ status, ok: status === 200, url: "", text: () => Promise.resolve(body) }) as unknown as Response;
  let outside: jest.SpyInstance;
  let os: { restore: () => void } | undefined;

  beforeEach(() => {
    mockApkDigest.mockResolvedValue(digest);
    outside = jest.spyOn(global, "fetch").mockImplementation(async (url) => (String(url).endsWith(".txt") ? reply(`${digest}  vectortrading-android-apk.apk\n`) : reply(release)));
    connect(null, { state: "unpaired", pairing: null, server: null, computer: null, computers: [] });
  });
  afterEach(() => {
    outside.mockRestore();
    os?.restore();
    os = undefined;
  });

  it("installs a verified download on Android, with no computer paired", async () => {
    os = jest.replaceProperty(Platform, "OS", "android");
    await draw("about");
    expect(outside).not.toHaveBeenCalled();
    await press("Check for a new app");
    expect(await screen.findByText("The newest release is 0.2.0.")).toBeTruthy();
    expect(screen.getByText("Phone fixes")).toBeTruthy();
    await press("Download and install the app");
    expect(await screen.findByText("The download is verified. Confirm the install on this device.")).toBeTruthy();
    expect(IntentLauncher.startActivityAsync).toHaveBeenCalledTimes(1);
    expect(Linking.openURL).not.toHaveBeenCalled();
  });

  it("installs nothing whose checksum is another one", async () => {
    os = jest.replaceProperty(Platform, "OS", "android");
    mockApkDigest.mockResolvedValue("e".repeat(64));
    await draw("about");
    await press("Check for a new app");
    await press("Download and install the app");
    expect(await screen.findByText("The download is not the published one. Nothing was installed.")).toBeTruthy();
    expect(IntentLauncher.startActivityAsync).not.toHaveBeenCalled();
    expect(Linking.openURL).not.toHaveBeenCalled();
  });

  it("opens the release page on iOS", async () => {
    os = jest.replaceProperty(Platform, "OS", "ios");
    await draw("about");
    await press("Check for a new app");
    await press("Open the release page");
    expect(Linking.openURL).toHaveBeenCalledWith(pageUrl);
    expect(IntentLauncher.startActivityAsync).not.toHaveBeenCalled();
    expect(screen.getByText("The release page is open in the browser. Install the new version from there.")).toBeTruthy();
  });

  it.each([
    ["no release", () => Promise.resolve(reply("{}", 404)), "No release is published yet"],
    ["no internet", () => Promise.reject(new TypeError("Network request failed")), "The releases did not answer. Check the internet connection and try again."],
  ])("explains %s and offers no install", async (_name, answered, text) => {
    outside.mockImplementation(answered);
    await draw("about");
    await press("Check for a new app");
    expect(screen.getByText(text)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /install|release page/i })).toBeNull();
  });

  it("installs a small update over the air when the build has it", async () => {
    mockOta.isEnabled = true;
    mockOta.checkForUpdateAsync.mockResolvedValue({ isAvailable: true });
    mockOta.fetchUpdateAsync.mockResolvedValue({ isNew: true });
    mockOta.reloadAsync.mockResolvedValue(undefined);
    await draw("about");
    await press("Check for a new app");
    await press("Install and restart the app");
    expect(mockOta.reloadAsync).toHaveBeenCalledTimes(1);
    expect(screen.getByText("The small update is here. The app restarts.")).toBeTruthy();
  });
});

describe("troubleshooting", () => {
  const copied = () => (Clipboard.setStringAsync as jest.Mock).mock.calls.at(-1)?.[0] as string;

  it("copies the facts of the computer that is open, and no key", async () => {
    connect(computerWith({}), { recentErrors: [{ time: "2026-12-06T08:00:00Z", kind: "NETWORK", code: "NETWORK", command: ["chat", "send", "my secret words"] }] });
    await draw("troubleshooting");
    await press("Copy diagnostics");
    expect(screen.getByText("Copied")).toBeTruthy();
    expect(copied()).toContain("host:port: 10.0.0.1:8765");
    expect(copied()).toContain("server_version: 0.3.0 (engine 0.3.0, python 3.12.3)");
    expect(copied()).toContain("NETWORK NETWORK chat send");
    expect(copied()).not.toMatch(/secret|token|fingerprint|fp:/i);
  });

  it("copies what this device knows also when the computer does not answer", async () => {
    connect(
      computerWith({
        version: () => {
          throw new RemoteError("NETWORK", "no");
        },
      }),
      { state: "unreachable" },
    );
    await draw("troubleshooting");
    expect(await screen.findByText("The diagnostics did not load")).toBeTruthy();
    await press("Copy diagnostics");
    expect(copied()).toContain("connection_state: unreachable");
    expect(copied()).toContain("server_version: 0.3.0");
  });

  it("tries the open computer again, and only that one", async () => {
    connect(computerWith({}));
    await draw("troubleshooting");
    await press("Check the connection");
    expect(open.mock.calls).toEqual([["d_desk"]]);
  });
});

describe("new chats", () => {
  const agents = { items: [{ id: "father", name: "father", description: "Leads", kind: "father", enabled: true, harness: { name: "claude", model: null } }] };
  const harness = (id: string) => ({ name: id, display_name: id, status: "ready", detected: true, enabled: true, state: "ready", models: [] });
  const models = (id: string) => ({ items: [{ id, name: id.toUpperCase(), description: "", is_default: true, reasoning_levels: [] }] });

  it("asks a harness for its models only when they are needed, one after the other", async () => {
    let first!: (data: unknown) => void;
    const pc = computerWith({
      "bots list": agents,
      "chat harnesses list": { items: [harness("claude"), harness("codex")] },
      "chat models -- claude": () => new Promise((resolve) => (first = resolve)),
      "chat models": models("gpt"),
    });
    connect(pc);
    await draw("new-chat");
    expect(await screen.findByText("father")).toBeTruthy();
    expect(sent(pc, "chat models")).toHaveLength(0);

    await press(/^Model/);
    expect(sent(pc, "chat models")).toHaveLength(1);
    await act(async () => first(models("opus")));
    expect(sent(pc, "chat models")).toHaveLength(2);
    await fireEvent.press(await screen.findByText("OPUS"));
    expect(change).toHaveBeenCalledWith({ newChat: { agent: null, harness: "claude", model: "opus" } });
  });

  it("asks at once for the models of the harness that is chosen", async () => {
    const pc = computerWith({ "bots list": agents, "chat harnesses list": { items: [harness("claude"), harness("codex")] }, "chat models": models("opus") });
    connect(pc);
    await draw("new-chat", { newChat: { agent: null, harness: "claude", model: "opus" } });
    expect(await screen.findAllByText(/OPUS/)).not.toHaveLength(0);
    expect(sent(pc, "chat models")).toHaveLength(1);
  });
});

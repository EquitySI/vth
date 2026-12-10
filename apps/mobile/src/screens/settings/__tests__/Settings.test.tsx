import { Platform, Text } from "react-native";
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import * as Clipboard from "expo-clipboard";
import { useRouter } from "expo-router";
import * as Linking from "expo-linking";
import * as IntentLauncher from "expo-intent-launcher";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { Settings } from "../Settings";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { RemoteError } from "../../../api/errors";
import * as providerModule from "../../../connection/provider";
import { LOCALE_STORAGE_KEY } from "../../../i18n";

jest.mock("expo-clipboard", () => ({
  setStringAsync: jest.fn().mockResolvedValue(true),
}));

jest.mock("expo-linking", () => ({
  openURL: jest.fn(),
}));

jest.mock("expo-application", () => ({ nativeApplicationVersion: "0.1.0" }));

jest.mock("expo-constants", () => ({
  __esModule: true,
  default: { executionEnvironment: "standalone", expoConfig: { version: "0.1.0" } },
}));

const mockApkDigest = jest.fn();

jest.mock("expo-file-system", () => {
  class MockFile {
    static downloadFileAsync() {
      return Promise.resolve({
        contentUri: "content://vt/apk",
        digest: mockApkDigest,
        delete: jest.fn(),
      });
    }
  }
  return { File: MockFile, Paths: { cache: "file:///cache" } };
});

jest.mock("expo-intent-launcher", () => ({
  startActivityAsync: jest.fn().mockResolvedValue({ resultCode: 0 }),
}));

const mockOta = {
  isEnabled: false,
  checkForUpdateAsync: jest.fn(),
  fetchUpdateAsync: jest.fn(),
  reloadAsync: jest.fn(),
};

jest.mock("expo-updates", () => mockOta);

jest.mock("expo-router", () => ({
  useRouter: jest.fn(),
}));

jest.mock("../../../connection/provider", () => {
  const original = jest.requireActual("../../../connection/provider");
  return {
    ...original,
    useConnection: jest.fn(),
  };
});


import { wrap } from "../../../design/primitives/__tests__/harness";
import { UpdateNoticeProvider, useUpdateNotice } from "../../app-shell/updateNotice";

type Press = Parameters<typeof fireEvent.press>[0];

describe("Settings (Spec 30 Section 6.10.10)", () => {
  const mockPush = jest.fn();
  const mockReplace = jest.fn();
  const mockUnpair = jest.fn();
  const mockTransportRun = jest.fn();

  const mockPairing: providerModule.SafePairing = {
    scheme: "http",
    host: "192.168.1.50",
    port: 8765,
    deviceId: "d_dev_99",
    deviceName: "My Pixel",
    serverName: "trading-pc",
    serverVersion: "0.1.0",
    homeLabel: "main-workspace",
    pairedAt: "2026-11-22T04:30:00.000Z",
  };

  const mockServer = { name: "trading-pc", version: "0.1.0", home_label: "main-workspace" };

  const mockMeResponse = {
    device_id: "d_dev_99",
    name: "My Pixel",
    platform: "android" as const,
    scope: "mobile" as const,
    created: "2026-11-22T04:30:00.000Z",
    last_seen: "2026-11-22T04:55:00.000Z",
    server: mockServer,
  };

  const mockTransport = { run: mockTransportRun, stream: jest.fn() };

  const connection = (overrides: Record<string, unknown> = {}) => ({
    state: "connected",
    pairing: mockPairing,
    server: mockServer,
    meResponse: mockMeResponse,
    error: null,
    recentErrors: [],
    unauthorizedNotice: null,
    transport: mockTransport,
    pair: jest.fn(),
    unpair: mockUnpair,
    retry: jest.fn(),
    clearNotice: jest.fn(),
    ...overrides,
  });
  const useConnectionValue = (overrides: Record<string, unknown> = {}) =>
    (providerModule.useConnection as jest.Mock).mockReturnValue(connection(overrides));

  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
    (Linking.openURL as jest.Mock).mockResolvedValue(true);
    (useRouter as jest.Mock).mockReturnValue({ push: mockPush, replace: mockReplace });
    mockTransportRun.mockResolvedValue({
      ok: true,
      schema: "vt.version.v1",
      data: { version: "0.1.0", engine: "0.1.0", python: "3.12.3" },
    });
    useConnectionValue();
  });

  afterEach(async () => {
    await cleanup();
  });

  const renderScreen = () => renderIn(<Settings />);
  const tree = () => wrap(<Settings />);
  const button = (name: string | RegExp) => screen.getByRole("button", { name });
  const press = async (element: Press) => {
    await fireEvent.press(element);
  };
  const pressButton = async (name: string | RegExp) => press(button(name));

  it("renders server connection details, version, badge, and device info", async () => {
    await renderScreen();

    expect(screen.getByText("trading-pc")).toBeTruthy();
    expect(screen.getByText("192.168.1.50:8765")).toBeTruthy();
    expect(screen.getByText("LAN, not encrypted")).toBeTruthy();
    expect(screen.getByText("My Pixel")).toBeTruthy();
    expect(screen.getByText("d_dev_99")).toBeTruthy();
    expect(screen.getByText("mobile")).toBeTruthy();
    expect(screen.getByText("Vector Trading Harness Mobile v0.1.0")).toBeTruthy();

    expect(mockTransportRun).toHaveBeenCalledWith(["version"]);
    expect(await screen.findByText("v0.1.0 (engine 0.1.0, python 3.12.3)")).toBeTruthy();
  });

  it("has no Data section and no harness table (Spec 30 section 6.10.10)", async () => {
    await renderScreen();

    expect(screen.queryByText(/^Data$/)).toBeNull();
    expect(screen.queryByText(/^Harnesses?$/)).toBeNull();
    expect(screen.queryByText(/cache/i)).toBeNull();
  });

  it("says there is no pairing, and offers no unpair, when the phone is not paired", async () => {
    useConnectionValue({ state: "unpaired", pairing: null, server: null, meResponse: null, transport: null });
    await renderScreen();

    expect(screen.getByText("No active pairing")).toBeTruthy();
    expect(button("Unpair this phone")).toBeDisabled();
  });

  it("switches theme mode when a theme choice is pressed", async () => {
    await renderScreen();
    const radio = (name: string) => screen.getByRole("radio", { name });

    expect(radio("Light").props.accessibilityState.checked).toBe(true);
    await press(radio("Dark"));
    expect(radio("Dark").props.accessibilityState.checked).toBe(true);
    expect(radio("Light").props.accessibilityState.checked).toBe(false);
    await press(radio("System"));
    expect(radio("System").props.accessibilityState.checked).toBe(true);
  });

  it("copies diagnostics text to clipboard and displays feedback", async () => {
    await renderScreen();

    await pressButton("Copy Diagnostics");

    expect(Clipboard.setStringAsync).toHaveBeenCalledTimes(1);
    const copiedText = (Clipboard.setStringAsync as jest.Mock).mock.calls[0][0];
    expect(copiedText).toContain("app_version:");
    expect(copiedText).toContain("server_name: trading-pc");
    expect(copiedText).toContain("device_id: d_dev_99");

    expect(await screen.findByText("Diagnostics Copied!")).toBeTruthy();
  });

  it("navigates to /pair when 'Pair with another PC' is pressed", async () => {
    await renderScreen();

    await pressButton("Pair with another PC");

    expect(mockPush).toHaveBeenCalledWith("/pair");
  });

  it("opens confirm dialog on unpair and navigates to /pair on confirmation", async () => {
    mockUnpair.mockResolvedValue(undefined);
    await renderScreen();

    await pressButton("Unpair this phone");

    const question =
      "Are you sure you want to unpair from this server? You will need to enter a new pairing code on the PC to reconnect.";
    expect(screen.getByText(question)).toBeTruthy();
    expect(mockUnpair).not.toHaveBeenCalled();

    await pressButton("Unpair");

    await waitFor(() => {
      expect(mockUnpair).toHaveBeenCalledTimes(1);
      expect(mockReplace).toHaveBeenCalledWith("/pair");
      expect(screen.queryByText(question)).toBeNull();
    });
  });

  it("keeps the pairing when the question is cancelled", async () => {
    await renderScreen();

    await pressButton("Unpair this phone");
    await pressButton("Cancel");

    expect(mockUnpair).not.toHaveBeenCalled();
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("unpair clears storage and redirects to /pair even if server call fails or is unreachable", async () => {
    mockUnpair.mockResolvedValue(undefined);
    useConnectionValue({ state: "unreachable", error: "Server unreachable", transport: null });
    await renderScreen();

    await pressButton("Unpair this phone");
    await pressButton("Unpair");

    await waitFor(() => {
      expect(mockUnpair).toHaveBeenCalledTimes(1);
      expect(mockReplace).toHaveBeenCalledWith("/pair");
    });
  });

  describe("Documentation & Tutorial", () => {
    const connectionWith = (pairing: providerModule.SafePairing | null) => ({
      state: pairing ? "connected" : "unpaired",
      pairing,
      server: pairing ? mockServer : null,
      meResponse: null,
      transport: null,
    });

    it("opens the http tutorial URL when the button is pressed", async () => {
      await renderScreen();

      expect(screen.getByText("Documentation & Tutorial")).toBeTruthy();
      await pressButton(/Open Web Tutorial/);

      expect(Linking.openURL).toHaveBeenCalledTimes(1);
      expect(Linking.openURL).toHaveBeenCalledWith("http://192.168.1.50:8765/tutorial");
    });

    it("opens the https tutorial URL for an https pairing", async () => {
      useConnectionValue(connectionWith({ ...mockPairing, scheme: "https", host: "pc.example.net", port: 9443 }));
      await renderScreen();

      await pressButton(/Open Web Tutorial/);

      expect(Linking.openURL).toHaveBeenCalledWith("https://pc.example.net:9443/tutorial");
    });

    it("disables the button and explains why when unpaired", async () => {
      useConnectionValue(connectionWith(null));
      await renderScreen();

      expect(button(/Open Web Tutorial/)).toBeDisabled();
      expect(screen.getByText("Pair this phone with a PC to open the Web Tutorial.")).toBeTruthy();

      await press(button(/Open Web Tutorial/));
      expect(Linking.openURL).not.toHaveBeenCalled();
    });

    it("shows an error hint when the browser cannot be opened", async () => {
      (Linking.openURL as jest.Mock).mockRejectedValue(new Error("no browser"));
      await renderScreen();

      await pressButton(/Open Web Tutorial/);

      expect((await screen.findAllByText(/Could not open the tutorial/)).length).toBeGreaterThan(0);
    });
  });

  describe("Language Selector (I18N-04)", () => {
    it("switches between EN and VI and persists selection to AsyncStorage", async () => {
      await renderScreen();

      expect(screen.getByText("Language")).toBeTruthy();
      expect(screen.getByText("Appearance")).toBeTruthy();
      expect(screen.getByText("Server Connection")).toBeTruthy();

      await press(screen.getByRole("radio", { name: "VI" }));

      expect(AsyncStorage.setItem).toHaveBeenCalledWith(LOCALE_STORAGE_KEY, "vi");
      expect(screen.getByText("Ngôn ngữ")).toBeTruthy();
      expect(screen.getByText("Giao diện")).toBeTruthy();
      expect(screen.getByText("Kết nối Server")).toBeTruthy();
      expect(screen.getByText("Hủy ghép nối điện thoại")).toBeTruthy();

      await press(screen.getByRole("radio", { name: "EN" }));

      expect(AsyncStorage.setItem).toHaveBeenCalledWith(LOCALE_STORAGE_KEY, "en");
      expect(screen.getByText("Language")).toBeTruthy();
      expect(screen.getByText("Appearance")).toBeTruthy();
      expect(screen.getByText("Unpair this phone")).toBeTruthy();
    });

    it("restores saved VI locale on mount", async () => {
      await AsyncStorage.setItem(LOCALE_STORAGE_KEY, "vi");

      await renderScreen();
      expect(await screen.findByText("Ngôn ngữ")).toBeTruthy();
      expect(await screen.findByText("Thao tác")).toBeTruthy();
    });
  });

  describe("Paired PC update (UPD-05)", () => {
    const checkData = (overrides: Record<string, unknown> = {}) => ({
      current_version: "0.1.0",
      latest_version: "0.2.0",
      update_available: true,
      install_mode: "pip_wheel",
      release_url: "https://github.com/EquitySI/vth-oss/releases/tag/v0.2.0",
      published_at: "2026-11-20T00:00:00Z",
      notes: "Faster server",
      assets: [],
      ...overrides,
    });

    const installData = (overrides: Record<string, unknown> = {}) => ({
      updated: true,
      version: "0.2.0",
      restart_required: true,
      install_mode: "pip_wheel",
      message: "Installed 0.2.0. Restart pbt to use it. SHA256 verified.",
      ...overrides,
    });

    const answerCheck = (reply: () => Promise<unknown>) => {
      mockTransportRun.mockImplementation((argv: string[]) =>
        argv[0] === "update" ? reply() : Promise.resolve({ ok: true, schema: "vt.version.v1", data: { version: "0.1.0" } }),
      );
    };
    const checkOk = (data: unknown) => () => Promise.resolve({ ok: true, schema: "vt.update.check.v1", data });

    /** A stream that the test drives by hand. */
    const controlledStream = () => {
      let emit: (event: Record<string, unknown>) => void = () => undefined;
      let resolve!: (envelope: unknown) => void;
      let reject!: (error: unknown) => void;
      const cancel = jest.fn();
      const done = new Promise((res, rej) => {
        resolve = res;
        reject = rej;
      });
      mockTransport.stream.mockImplementation((_argv: string[], onEvent: typeof emit) => {
        emit = onEvent;
        return { callId: Promise.resolve("c_1"), cancel, done };
      });
      return {
        cancel,
        emit: (event: Record<string, unknown>) => emit(event),
        finish: (data: unknown) => resolve({ ok: true, schema: "vt.update.install.v1", data }),
        fail: (error: unknown) => reject(error),
      };
    };

    const updateRuns = () => mockTransportRun.mock.calls.filter(([argv]) => argv[0] === "update");
    const CHECK = "Check for PC update";
    const INSTALL = "Download & Install PC Update";

    it("sends no update request until the user asks for one", async () => {
      const fetchSpy = jest.spyOn(global, "fetch");
      await renderScreen();

      expect(screen.getByText("Server Update")).toBeTruthy();
      expect(screen.queryByRole("button", { name: INSTALL })).toBeNull();
      expect(updateRuns()).toHaveLength(0);
      expect(mockTransport.stream).not.toHaveBeenCalled();
      expect(fetchSpy).not.toHaveBeenCalled();
      fetchSpy.mockRestore();
    });

    it("checks and installs a pip_wheel update with progress and a restart notice", async () => {
      answerCheck(checkOk(checkData()));
      const stream = controlledStream();
      await renderScreen();

      await pressButton(CHECK);

      expect(updateRuns()).toEqual([[["update", "check", "--force"], { timeoutMs: 60000 }]]);
      expect(screen.getByText("PC version: 0.1.0")).toBeTruthy();
      expect(screen.getByText("Latest version: 0.2.0")).toBeTruthy();
      expect(screen.getByText("Install mode: pip_wheel")).toBeTruthy();
      expect(screen.getByText("Faster server")).toBeTruthy();
      expect(screen.queryByText(/Desktop updater|git pull/)).toBeNull();

      await pressButton(INSTALL);
      expect(mockTransport.stream.mock.calls[0][0]).toEqual(["update", "install", "--force", "--ndjson"]);
      expect(screen.getByText("Starting")).toBeTruthy();
      expect(button(CHECK)).toBeDisabled();

      await act(async () => {
        stream.emit({ event: "progress", stage: "downloading", percent: 37.4, label: "a.whl" });
      });
      expect(screen.getByText("Downloading 37% a.whl")).toBeTruthy();

      await act(async () => {
        stream.finish(installData());
      });
      expect(screen.getByText("Installed version 0.2.0 on the PC.")).toBeTruthy();
      expect(screen.getByText(/Restart required/)).toBeTruthy();
      expect(screen.queryByText(/Downloading/)).toBeNull();
      expect(screen.queryByRole("button", { name: INSTALL })).toBeNull();
    });

    it.each([
      ["frozen_sidecar", "Desktop updater"],
      ["editable_git", "git pull and make install"],
    ])("shows the %s hint before and after an install", async (mode, hint) => {
      answerCheck(checkOk(checkData({ install_mode: mode })));
      const stream = controlledStream();
      await renderScreen();

      await pressButton(CHECK);
      expect(screen.getByText(new RegExp(hint))).toBeTruthy();

      await pressButton(INSTALL);
      await act(async () => {
        stream.finish(installData({ updated: false, version: "0.1.0", restart_required: false, install_mode: mode }));
      });
      expect(screen.getByText(new RegExp(hint))).toBeTruthy();
      expect(screen.queryByText(/Restart required/)).toBeNull();
    });

    it.each([
      [{ latest_version: "0.1.0", update_available: false }, "The PC server is up to date."],
      [{ latest_version: null, update_available: false }, "No published release was found."],
    ])("offers no install for %p", async (overrides, text) => {
      answerCheck(checkOk(checkData(overrides)));
      await renderScreen();

      await pressButton(CHECK);

      expect(screen.getByText(text)).toBeTruthy();
      expect(screen.queryByRole("button", { name: INSTALL })).toBeNull();
    });

    it("explains a server that does not let the phone update it", async () => {
      answerCheck(() => Promise.reject(new RemoteError("FORBIDDEN_COMMAND", "Forbidden command", 403)));
      await renderScreen();

      await pressButton(CHECK);

      expect(screen.getByText(/does not allow updates from the phone/)).toBeTruthy();
    });

    it("reports a connection lost during the install and allows another try", async () => {
      answerCheck(checkOk(checkData()));
      const stream = controlledStream();
      await renderScreen();
      await pressButton(CHECK);
      await pressButton(INSTALL);

      await act(async () => {
        stream.fail(new RemoteError("NETWORK", "socket closed"));
      });

      expect(screen.getByText(/lost during the install/)).toBeTruthy();
      expect(button(INSTALL)).toBeEnabled();
    });

    it("ignores a second press while an install runs", async () => {
      answerCheck(checkOk(checkData()));
      controlledStream();
      await renderScreen();
      await pressButton(CHECK);

      await pressButton(INSTALL);
      await pressButton(INSTALL);

      expect(mockTransport.stream).toHaveBeenCalledTimes(1);
    });

    it("is hidden while the PC is not connected", async () => {
      useConnectionValue({ state: "reconnecting" });
      await renderScreen();
      expect(screen.queryByText("Server Update")).toBeNull();
    });

    it("keeps a running install while the connection drops and returns", async () => {
      answerCheck(checkOk(checkData()));
      const stream = controlledStream();
      const view = await renderScreen();
      await pressButton(CHECK);
      await pressButton(INSTALL);

      useConnectionValue({ state: "checking" });
      await view.rerender(tree());
      expect(screen.getByText("Starting")).toBeTruthy();

      await act(async () => {
        stream.finish(installData());
      });
      expect(screen.getByText(/Restart required/)).toBeTruthy();
      expect(button(CHECK)).toBeDisabled();
      expect(stream.cancel).not.toHaveBeenCalled();
    });

    it("forgets the result of one PC after pairing with another", async () => {
      answerCheck(checkOk(checkData()));
      const view = await renderScreen();
      await pressButton(CHECK);
      expect(screen.getByText("PC version: 0.1.0")).toBeTruthy();

      useConnectionValue({ pairing: { ...mockPairing, deviceId: "d_other" } });
      await view.rerender(tree());

      expect(screen.queryByText("PC version: 0.1.0")).toBeNull();
    });

    it("keeps a pending check and a running install across locale switches", async () => {
      let finishCheck!: (value: unknown) => void;
      answerCheck(
        () =>
          new Promise((resolve) => {
            finishCheck = resolve;
          }),
      );
      const stream = controlledStream();
      await renderScreen();
      await pressButton(CHECK);

      await press(screen.getByRole("radio", { name: "VI" }));
      await act(async () => {
        finishCheck({ ok: true, schema: "vt.update.check.v1", data: checkData() });
      });

      expect(updateRuns()).toHaveLength(1);
      expect(mockTransportRun.mock.calls.filter(([argv]) => argv[0] === "version")).toHaveLength(1);
      expect(screen.getByText("Version trên PC: 0.1.0")).toBeTruthy();

      await pressButton(/Download & Install PC Update|Tải|Cài/);
      await act(async () => {
        stream.emit({ event: "progress", stage: "installing", percent: 80, label: "pip" });
      });
      expect(screen.getByText("Đang cài đặt 80% pip")).toBeTruthy();

      await press(screen.getByRole("radio", { name: "EN" }));
      expect(screen.getByText("Installing 80% pip")).toBeTruthy();
      expect(mockTransport.stream).toHaveBeenCalledTimes(1);
      expect(stream.cancel).not.toHaveBeenCalled();

      await act(async () => {
        stream.finish(installData());
      });
      await press(screen.getByRole("radio", { name: "VI" }));
      expect(screen.getByText(/Cần restart/)).toBeTruthy();
      expect(updateRuns()).toHaveLength(1);
    });
  });

  describe("Mobile app update (UPD-05)", () => {
    const download = "https://github.com/EquitySI/vth-oss/releases/download/v0.2.0";
    const apkUrl = `${download}/vectortrading-android-apk.apk`;
    const sumsUrl = `${download}/SHA256SUMS-mobile.txt`;
    const pageUrl = "https://github.com/EquitySI/vth-oss/releases/tag/v0.2.0";
    const digest = "d".repeat(64);
    const CHECK = "Check for app update";

    let fetchSpy: jest.SpyInstance;

    const reply = (body: string, status = 200) =>
      ({ status, ok: status === 200, url: "", text: () => Promise.resolve(body) }) as unknown as Response;

    const release = JSON.stringify({
      tag_name: "v0.2.0",
      html_url: pageUrl,
      body: "Phone fixes",
      assets: [
        { name: "vectortrading-android-apk.apk", browser_download_url: apkUrl },
        { name: "SHA256SUMS-mobile.txt", browser_download_url: sumsUrl },
      ],
    });

    beforeEach(() => {
      mockOta.isEnabled = false;
      mockApkDigest.mockResolvedValue(digest);
      fetchSpy = jest
        .spyOn(global, "fetch")
        .mockImplementation(async (url) => (String(url) === sumsUrl ? reply(`${digest}  vectortrading-android-apk.apk\n`) : reply(release)));
    });

    afterEach(() => {
      fetchSpy.mockRestore();
    });

    it("downloads and installs a verified APK on Android", async () => {
      const os = jest.replaceProperty(Platform, "OS", "android");
      try {
        await renderScreen();
        await pressButton(CHECK);

        expect(await screen.findByText("Latest release: 0.2.0")).toBeTruthy();
        expect(screen.getByText("Phone fixes")).toBeTruthy();
        expect(button("Download & Install APK")).toBeTruthy();

        await pressButton("Download & Install APK");

        expect(await screen.findByText(/APK verified/)).toBeTruthy();
        expect(IntentLauncher.startActivityAsync).toHaveBeenCalledTimes(1);
        expect(Linking.openURL).not.toHaveBeenCalled();
      } finally {
        os.restore();
      }
    });

    it("installs nothing when the APK checksum does not match", async () => {
      const os = jest.replaceProperty(Platform, "OS", "android");
      mockApkDigest.mockResolvedValue("e".repeat(64));
      try {
        await renderScreen();
        await pressButton(CHECK);
        await pressButton("Download & Install APK");

        expect(await screen.findByText(/does not match SHA256SUMS-mobile.txt/)).toBeTruthy();
        expect(IntentLauncher.startActivityAsync).not.toHaveBeenCalled();
        expect(Linking.openURL).not.toHaveBeenCalled();
      } finally {
        os.restore();
      }
    });

    it("opens the release page on iOS", async () => {
      const os = jest.replaceProperty(Platform, "OS", "ios");
      try {
        await renderScreen();
        await pressButton(CHECK);
        expect(button("Open release page")).toBeTruthy();

        await pressButton("Open release page");

        expect(Linking.openURL).toHaveBeenCalledWith(pageUrl);
        expect(IntentLauncher.startActivityAsync).not.toHaveBeenCalled();
        expect(screen.getByText(/TestFlight/)).toBeTruthy();
      } finally {
        os.restore();
      }
    });

    it.each([
      ["a 404", () => Promise.resolve(reply("{}", 404)), "No published release was found."],
      [
        "no network",
        () => Promise.reject(new TypeError("Network request failed")),
        "Could not reach GitHub. Check the internet connection and try again.",
      ],
    ])("explains %s and offers no install", async (_name, answer, text) => {
      fetchSpy.mockImplementation(answer);
      await renderScreen();

      await pressButton(CHECK);

      expect(screen.getByText(text)).toBeTruthy();
      expect(screen.queryByRole("button", { name: /Download & Install APK|Open release page/ })).toBeNull();
      expect(screen.queryByRole("button", { name: "Install OTA update" })).toBeNull();
    });

    it("checks for an app update without a paired PC", async () => {
      useConnectionValue({ state: "unpaired", pairing: null, server: null, meResponse: null, transport: null });
      await renderScreen();

      await pressButton(CHECK);

      expect(screen.getByText("Latest release: 0.2.0")).toBeTruthy();
      expect(screen.queryByText("Server Update")).toBeNull();
    });

    it("applies an OTA update when expo-updates is enabled", async () => {
      mockOta.isEnabled = true;
      mockOta.checkForUpdateAsync.mockResolvedValue({ isAvailable: true });
      mockOta.fetchUpdateAsync.mockResolvedValue({ isNew: true });
      mockOta.reloadAsync.mockResolvedValue(undefined);
      await renderScreen();

      await pressButton(CHECK);
      await pressButton("Install OTA update");

      expect(mockOta.reloadAsync).toHaveBeenCalledTimes(1);
      expect(screen.getByText(/restart/)).toBeTruthy();
    });

    it("keeps one pending check across a locale switch and shows it translated", async () => {
      let finish!: (response: Response) => void;
      fetchSpy.mockImplementation(
        () =>
          new Promise((resolve) => {
            finish = resolve;
          }),
      );
      await renderScreen();
      await pressButton(CHECK);

      await press(screen.getByRole("radio", { name: "VI" }));
      await act(async () => {
        finish(reply(release));
      });

      expect(fetchSpy).toHaveBeenCalledTimes(1);
      expect(screen.getByText("Có version app mới.")).toBeTruthy();

      await press(screen.getByRole("radio", { name: "EN" }));
      expect(screen.getByText("A new app version is available.")).toBeTruthy();
      expect(fetchSpy).toHaveBeenCalledTimes(1);
    });
  });

  describe("what the system menu says of an update", () => {
    function Probe() {
      return <Text>{`menu says: ${useUpdateNotice().latest ?? "nothing"}`}</Text>;
    }
    const inShell = () =>
      renderIn(
        <UpdateNoticeProvider>
          <Probe />
          <Settings />
        </UpdateNoticeProvider>,
      );

    it("names the newer version of the PC once a check found it", async () => {
      mockTransportRun.mockImplementation((argv: string[]) =>
        argv[0] === "update"
          ? Promise.resolve({
              ok: true,
              schema: "vt.update.check.v1",
              data: {
                current_version: "0.1.0",
                latest_version: "0.2.0",
                update_available: true,
                install_mode: "pip_wheel",
                release_url: "",
                published_at: "",
                notes: "",
                assets: [],
              },
            })
          : Promise.resolve({ ok: true, schema: "vt.version.v1", data: { version: "0.1.0" } }),
      );
      await inShell();
      expect(screen.getByText("menu says: nothing")).toBeTruthy();

      await pressButton("Check for PC update");

      expect(screen.getByText("menu says: 0.2.0")).toBeTruthy();
    });
  });
});

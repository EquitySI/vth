import React from "react";
import { Platform } from "react-native";
import { render, fireEvent, waitFor, act, cleanup } from "@testing-library/react-native";
import * as Clipboard from "expo-clipboard";
import { useRouter } from "expo-router";
import * as Linking from "expo-linking";
import * as IntentLauncher from "expo-intent-launcher";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { SettingsScreen } from "../SettingsScreen";
import { RemoteError } from "../../../api/errors";
import * as providerModule from "../../../connection/provider";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { I18nProvider, LOCALE_STORAGE_KEY } from "../../../i18n";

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

describe("SettingsScreen (Spec 30 Section 6.10.10)", () => {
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

  const mockServer = {
    name: "trading-pc",
    version: "0.1.0",
    home_label: "main-workspace",
  };

  const mockMeResponse = {
    device_id: "d_dev_99",
    name: "My Pixel",
    platform: "android" as const,
    scope: "mobile" as const,
    created: "2026-11-22T04:30:00.000Z",
    last_seen: "2026-11-22T04:55:00.000Z",
    server: mockServer,
  };

  const mockTransport = {
    run: mockTransportRun,
    stream: jest.fn(),
  };

  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
    (Linking.openURL as jest.Mock).mockResolvedValue(true);
    (useRouter as jest.Mock).mockReturnValue({
      push: mockPush,
      replace: mockReplace,
    });
    mockTransportRun.mockResolvedValue({
      ok: true,
      schema: "vt.version.v1",
      data: {
        version: "0.1.0",
        engine: "0.1.0",
        python: "3.12.3",
      },
    });
    (providerModule.useConnection as jest.Mock).mockReturnValue({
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
    });
  });

  afterEach(() => {
    cleanup();
  });

  const renderScreen = async () =>
    await render(
      <I18nProvider>
        <ThemeProvider>
          <SettingsScreen />
        </ThemeProvider>
      </I18nProvider>
    );

  it("renders server connection details, version, badge, and device info", async () => {
    const { getByTestId, findByText } = await renderScreen();

    expect(getByTestId("settings-server-name").props.children).toBe("trading-pc");
    expect(getByTestId("settings-endpoint").props.children).toBe("192.168.1.50:8765");
    expect(getByTestId("settings-device-name").props.children).toBe("My Pixel");
    expect(getByTestId("settings-device-id").props.children).toBe("d_dev_99");
    expect(getByTestId("settings-scope").props.children).toBe("mobile");

    expect(mockTransportRun).toHaveBeenCalledWith(["version"]);
    expect(
      await findByText("v0.1.0 (engine 0.1.0, python 3.12.3)")
    ).toBeTruthy();
  });

  it("switches theme mode when theme buttons are pressed", async () => {
    const { getByTestId } = await renderScreen();

    await act(async () => {
      fireEvent.press(getByTestId("theme-button-dark"));
    });

    await act(async () => {
      fireEvent.press(getByTestId("theme-button-light"));
    });
  });

  it("copies diagnostics text to clipboard and displays feedback", async () => {
    const { getByTestId, findByText } = await renderScreen();

    await act(async () => {
      fireEvent.press(getByTestId("copy-diagnostics-button"));
    });

    expect(Clipboard.setStringAsync).toHaveBeenCalledTimes(1);
    const copiedText = (Clipboard.setStringAsync as jest.Mock).mock.calls[0][0];
    expect(copiedText).toContain("app_version:");
    expect(copiedText).toContain("server_name: trading-pc");
    expect(copiedText).toContain("device_id: d_dev_99");

    expect(await findByText("Diagnostics Copied!")).toBeTruthy();
  });

  it("navigates to /pair when 'Pair with another PC' is pressed", async () => {
    const { getByTestId } = await renderScreen();

    await act(async () => {
      fireEvent.press(getByTestId("pair-another-button"));
    });

    expect(mockPush).toHaveBeenCalledWith("/pair");
  });

  it("opens confirm dialog on unpair and navigates to /pair on confirmation", async () => {
    mockUnpair.mockResolvedValue(undefined);
    const { getByTestId, getByText, queryByText } = await renderScreen();

    await act(async () => {
      fireEvent.press(getByTestId("unpair-phone-button"));
    });

    expect(getByText("Are you sure you want to unpair from this server? You will need to enter a new pairing code on the PC to reconnect.")).toBeTruthy();

    await act(async () => {
      fireEvent.press(getByText("Unpair"));
    });

    await waitFor(() => {
      expect(mockUnpair).toHaveBeenCalledTimes(1);
      expect(mockReplace).toHaveBeenCalledWith("/pair");
      expect(queryByText("Are you sure you want to unpair from this server?")).toBeNull();
    });
  });

  it("unpair clears storage and redirects to /pair even if server call fails or is unreachable", async () => {
    mockUnpair.mockResolvedValue(undefined);
    (providerModule.useConnection as jest.Mock).mockReturnValue({
      state: "unreachable",
      pairing: mockPairing,
      server: mockServer,
      meResponse: mockMeResponse,
      error: "Server unreachable",
      recentErrors: [],
      unauthorizedNotice: null,
      transport: null,
      pair: jest.fn(),
      unpair: mockUnpair,
      retry: jest.fn(),
      clearNotice: jest.fn(),
    });

    const { getByTestId, getByText } = await renderScreen();

    await act(async () => {
      fireEvent.press(getByTestId("unpair-phone-button"));
    });

    await act(async () => {
      fireEvent.press(getByText("Unpair"));
    });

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
      error: null,
      recentErrors: [],
      unauthorizedNotice: null,
      transport: null,
      pair: jest.fn(),
      unpair: mockUnpair,
      retry: jest.fn(),
      clearNotice: jest.fn(),
    });

    it("opens the http tutorial URL when the button is pressed", async () => {
      const { getByTestId, getByText } = await renderScreen();

      expect(getByText("Documentation & Tutorial")).toBeTruthy();
      await act(async () => {
        fireEvent.press(getByTestId("open-tutorial-button"));
      });

      expect(Linking.openURL).toHaveBeenCalledTimes(1);
      expect(Linking.openURL).toHaveBeenCalledWith("http://192.168.1.50:8765/tutorial");
    });

    it("opens the https tutorial URL for an https pairing", async () => {
      (providerModule.useConnection as jest.Mock).mockReturnValue(
        connectionWith({ ...mockPairing, scheme: "https", host: "pc.example.net", port: 9443 })
      );
      const { getByTestId } = await renderScreen();

      await act(async () => {
        fireEvent.press(getByTestId("open-tutorial-button"));
      });

      expect(Linking.openURL).toHaveBeenCalledWith("https://pc.example.net:9443/tutorial");
    });

    it("disables the button and explains why when unpaired", async () => {
      (providerModule.useConnection as jest.Mock).mockReturnValue(connectionWith(null));
      const { getByTestId } = await renderScreen();

      const button = getByTestId("open-tutorial-button");
      expect(button.props.accessibilityState.disabled).toBe(true);
      expect(getByTestId("settings-docs-hint")).toBeTruthy();

      await act(async () => {
        fireEvent.press(button);
      });
      expect(Linking.openURL).not.toHaveBeenCalled();
    });

    it("shows an error hint when the browser cannot be opened", async () => {
      (Linking.openURL as jest.Mock).mockRejectedValue(new Error("no browser"));
      const { getByTestId, findByText } = await renderScreen();

      await act(async () => {
        fireEvent.press(getByTestId("open-tutorial-button"));
      });

      expect(await findByText(/Could not open the tutorial/)).toBeTruthy();
    });
  });

  describe("Language Selector (I18N-04)", () => {
    it("switches between EN and VI and persists selection to AsyncStorage", async () => {
      const { getByTestId, getByText } = await renderScreen();

      expect(getByTestId("settings-language-card")).toBeTruthy();
      expect(getByText("Language")).toBeTruthy();
      expect(getByText("Appearance")).toBeTruthy();
      expect(getByText("Server Connection")).toBeTruthy();

      await act(async () => {
        fireEvent.press(getByTestId("language-button-vi"));
      });

      expect(AsyncStorage.setItem).toHaveBeenCalledWith(LOCALE_STORAGE_KEY, "vi");
      expect(getByText("Ngôn ngữ")).toBeTruthy();
      expect(getByText("Giao diện")).toBeTruthy();
      expect(getByText("Kết nối Server")).toBeTruthy();
      expect(getByText("Hủy ghép nối điện thoại")).toBeTruthy();
      // Technical / platform terms preserved in original English
      expect(getByText("Device ID:")).toBeTruthy();
      expect(getByText("Scope:")).toBeTruthy();

      await act(async () => {
        fireEvent.press(getByTestId("language-button-en"));
      });

      expect(AsyncStorage.setItem).toHaveBeenCalledWith(LOCALE_STORAGE_KEY, "en");
      expect(getByText("Language")).toBeTruthy();
      expect(getByText("Appearance")).toBeTruthy();
      expect(getByText("Unpair this phone")).toBeTruthy();
    });

    it("restores saved VI locale on mount", async () => {
      await AsyncStorage.setItem(LOCALE_STORAGE_KEY, "vi");

      const { findByText } = await renderScreen();
      expect(await findByText("Ngôn ngữ")).toBeTruthy();
      expect(await findByText("Thao tác")).toBeTruthy();
    });
  });

  describe("Paired PC update (UPD-05)", () => {
    const checkData = (overrides: Record<string, unknown> = {}) => ({
      current_version: "0.1.0",
      latest_version: "0.2.0",
      update_available: true,
      install_mode: "pip_wheel",
      release_url: "https://github.com/EquitySI/vector-trading/releases/tag/v0.2.0",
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
        argv[0] === "update"
          ? reply()
          : Promise.resolve({ ok: true, schema: "vt.version.v1", data: { version: "0.1.0" } })
      );
    };
    const checkOk = (data: unknown) => () =>
      Promise.resolve({ ok: true, schema: "vt.update.check.v1", data });

    /** A stream that the test drives by hand. */
    const controlledStream = () => {
      let emit: (event: Record<string, unknown>) => void = () => {};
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
        finish: (data: unknown) =>
          resolve({ ok: true, schema: "vt.update.install.v1", data }),
        fail: (error: unknown) => reject(error),
      };
    };

    const updateRuns = () =>
      mockTransportRun.mock.calls.filter(([argv]) => argv[0] === "update");

    const press = async (element: any) => {
      await act(async () => {
        fireEvent.press(element);
      });
    };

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

    const tree = () => (
      <I18nProvider>
        <ThemeProvider>
          <SettingsScreen />
        </ThemeProvider>
      </I18nProvider>
    );

    it("sends no update request until the user asks for one", async () => {
      const fetchSpy = jest.spyOn(global, "fetch");
      const { getByTestId, queryByTestId } = await renderScreen();

      expect(getByTestId("pc-update-section")).toBeTruthy();
      expect(queryByTestId("pc-update-install-button")).toBeNull();
      expect(updateRuns()).toHaveLength(0);
      expect(mockTransport.stream).not.toHaveBeenCalled();
      expect(fetchSpy).not.toHaveBeenCalled();
      fetchSpy.mockRestore();
    });

    it("checks and installs a pip_wheel update with progress and a restart notice", async () => {
      answerCheck(checkOk(checkData()));
      const stream = controlledStream();
      const { getByTestId, queryByTestId } = await renderScreen();

      await press(getByTestId("pc-update-check-button"));

      expect(updateRuns()).toEqual([[["update", "check", "--force"], { timeoutMs: 60000 }]]);
      expect(getByTestId("pc-update-current").props.children).toBe("PC version: 0.1.0");
      expect(getByTestId("pc-update-latest").props.children).toBe("Latest version: 0.2.0");
      expect(getByTestId("pc-update-mode").props.children).toBe("Install mode: pip_wheel");
      expect(getByTestId("pc-update-notes").props.children).toBe("Faster server");
      expect(queryByTestId("pc-update-mode-hint")).toBeNull();

      await press(getByTestId("pc-update-install-button"));
      expect(mockTransport.stream.mock.calls[0][0]).toEqual([
        "update",
        "install",
        "--force",
        "--ndjson",
      ]);
      expect(getByTestId("pc-update-progress").props.children).toBe("Starting");
      expect(
        getByTestId("pc-update-check-button").props.accessibilityState.disabled
      ).toBe(true);

      await act(async () => {
        stream.emit({ event: "progress", stage: "downloading", percent: 37.4, label: "a.whl" });
      });
      expect(getByTestId("pc-update-progress").props.children).toBe("Downloading 37% a.whl");

      await act(async () => {
        stream.finish(installData());
      });
      expect(getByTestId("pc-update-result").props.children).toBe(
        "Installed version 0.2.0 on the PC."
      );
      expect(getByTestId("pc-update-restart").props.children).toContain("Restart required");
      expect(queryByTestId("pc-update-progress")).toBeNull();
      expect(queryByTestId("pc-update-install-button")).toBeNull();
    });

    it.each([
      ["frozen_sidecar", "Desktop updater"],
      ["editable_git", "git pull and make install"],
    ])("shows the %s hint before and after an install", async (mode, hint) => {
      answerCheck(checkOk(checkData({ install_mode: mode })));
      const stream = controlledStream();
      const { getByTestId, queryByTestId } = await renderScreen();

      await press(getByTestId("pc-update-check-button"));
      expect(getByTestId("pc-update-mode-hint").props.children).toContain(hint);

      await press(getByTestId("pc-update-install-button"));
      await act(async () => {
        stream.finish(
          installData({
            updated: false,
            version: "0.1.0",
            restart_required: false,
            install_mode: mode,
          })
        );
      });
      expect(getByTestId("pc-update-result").props.children).toContain(hint);
      expect(queryByTestId("pc-update-restart")).toBeNull();
    });

    it.each([
      [{ latest_version: "0.1.0", update_available: false }, "The PC server is up to date."],
      [{ latest_version: null, update_available: false }, "No published release was found."],
    ])("offers no install for %p", async (overrides, text) => {
      answerCheck(checkOk(checkData(overrides)));
      const { getByTestId, queryByTestId } = await renderScreen();

      await press(getByTestId("pc-update-check-button"));

      expect(getByTestId("pc-update-status").props.children).toBe(text);
      expect(queryByTestId("pc-update-install-button")).toBeNull();
    });

    it("explains a server that does not let the phone update it", async () => {
      answerCheck(() =>
        Promise.reject(new RemoteError("FORBIDDEN_COMMAND", "Forbidden command", 403))
      );
      const { getByTestId } = await renderScreen();

      await press(getByTestId("pc-update-check-button"));

      expect(getByTestId("pc-update-error").props.children).toContain(
        "does not allow updates from the phone"
      );
    });

    it("reports a connection lost during the install and allows another try", async () => {
      answerCheck(checkOk(checkData()));
      const stream = controlledStream();
      const { getByTestId } = await renderScreen();
      await press(getByTestId("pc-update-check-button"));
      await press(getByTestId("pc-update-install-button"));

      await act(async () => {
        stream.fail(new RemoteError("NETWORK", "socket closed"));
      });

      expect(getByTestId("pc-update-error").props.children).toContain(
        "lost during the install"
      );
      expect(
        getByTestId("pc-update-install-button").props.accessibilityState.disabled
      ).toBe(false);
    });

    it("ignores a second press while an install runs", async () => {
      answerCheck(checkOk(checkData()));
      controlledStream();
      const { getByTestId } = await renderScreen();
      await press(getByTestId("pc-update-check-button"));

      await press(getByTestId("pc-update-install-button"));
      await press(getByTestId("pc-update-install-button"));

      expect(mockTransport.stream).toHaveBeenCalledTimes(1);
    });

    it("is hidden while the PC is not connected", async () => {
      useConnectionValue({ state: "reconnecting" });
      const { queryByTestId } = await renderScreen();
      expect(queryByTestId("pc-update-section")).toBeNull();
    });

    it("keeps a running install while the connection drops and returns", async () => {
      answerCheck(checkOk(checkData()));
      const stream = controlledStream();
      const view = await renderScreen();
      await press(view.getByTestId("pc-update-check-button"));
      await press(view.getByTestId("pc-update-install-button"));

      useConnectionValue({ state: "checking" });
      await view.rerender(tree());
      expect(view.getByTestId("pc-update-progress")).toBeTruthy();

      await act(async () => {
        stream.finish(installData());
      });
      expect(view.getByTestId("pc-update-restart")).toBeTruthy();
      expect(
        view.getByTestId("pc-update-check-button").props.accessibilityState.disabled
      ).toBe(true);
      expect(stream.cancel).not.toHaveBeenCalled();
    });

    it("forgets the result of one PC after pairing with another", async () => {
      answerCheck(checkOk(checkData()));
      const view = await renderScreen();
      await press(view.getByTestId("pc-update-check-button"));
      expect(view.getByTestId("pc-update-current")).toBeTruthy();

      useConnectionValue({ pairing: { ...mockPairing, deviceId: "d_other" } });
      await view.rerender(tree());

      expect(view.queryByTestId("pc-update-current")).toBeNull();
    });

    it("keeps a pending check and a running install across locale switches", async () => {
      let finishCheck!: (value: unknown) => void;
      answerCheck(
        () =>
          new Promise((resolve) => {
            finishCheck = resolve;
          })
      );
      const stream = controlledStream();
      const { getByTestId } = await renderScreen();
      await press(getByTestId("pc-update-check-button"));

      await press(getByTestId("language-button-vi"));
      await act(async () => {
        finishCheck({ ok: true, schema: "vt.update.check.v1", data: checkData() });
      });

      expect(updateRuns()).toHaveLength(1);
      expect(mockTransportRun.mock.calls.filter(([argv]) => argv[0] === "version")).toHaveLength(
        1
      );
      expect(getByTestId("pc-update-current").props.children).toBe("Version trên PC: 0.1.0");

      await press(getByTestId("pc-update-install-button"));
      await act(async () => {
        stream.emit({ event: "progress", stage: "installing", percent: 80, label: "pip" });
      });
      expect(getByTestId("pc-update-progress").props.children).toBe("Đang cài đặt 80% pip");

      await press(getByTestId("language-button-en"));
      expect(getByTestId("pc-update-progress").props.children).toBe("Installing 80% pip");
      expect(mockTransport.stream).toHaveBeenCalledTimes(1);
      expect(stream.cancel).not.toHaveBeenCalled();

      await act(async () => {
        stream.finish(installData());
      });
      await press(getByTestId("language-button-vi"));
      expect(getByTestId("pc-update-restart").props.children).toContain("Cần restart");
      expect(updateRuns()).toHaveLength(1);
    });
  });

  describe("Mobile app update (UPD-05)", () => {
    const download = "https://github.com/EquitySI/vector-trading/releases/download/v0.2.0";
    const apkUrl = `${download}/vectortrading-android-apk.apk`;
    const sumsUrl = `${download}/SHA256SUMS-mobile.txt`;
    const pageUrl = "https://github.com/EquitySI/vector-trading/releases/tag/v0.2.0";
    const digest = "d".repeat(64);

    let fetchSpy: jest.SpyInstance;

    const reply = (body: string, status = 200) =>
      ({
        status,
        ok: status === 200,
        url: "",
        text: () => Promise.resolve(body),
      }) as unknown as Response;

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
      fetchSpy = jest.spyOn(global, "fetch").mockImplementation(async (url) =>
        String(url) === sumsUrl
          ? reply(`${digest}  vectortrading-android-apk.apk\n`)
          : reply(release)
      );
    });

    afterEach(() => {
      fetchSpy.mockRestore();
    });

    const press = async (element: any) => {
      await act(async () => {
        fireEvent.press(element);
      });
    };

    it("downloads and installs a verified APK on Android", async () => {
      const os = jest.replaceProperty(Platform, "OS", "android");
      try {
        const { getByTestId, findByTestId, getByText } = await renderScreen();
        await press(getByTestId("app-update-check-button"));

        expect((await findByTestId("app-update-latest")).props.children).toBe(
          "Latest release: 0.2.0"
        );
        expect(getByTestId("app-update-notes").props.children).toBe("Phone fixes");
        expect(getByText("Download & Install APK")).toBeTruthy();

        await press(getByTestId("app-update-install-button"));

        await waitFor(() =>
          expect(getByTestId("app-update-install-result").props.children).toContain(
            "APK verified"
          )
        );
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
        const { getByTestId } = await renderScreen();
        await press(getByTestId("app-update-check-button"));
        await press(getByTestId("app-update-install-button"));

        await waitFor(() =>
          expect(getByTestId("app-update-install-result").props.children).toContain(
            "does not match SHA256SUMS-mobile.txt"
          )
        );
        expect(IntentLauncher.startActivityAsync).not.toHaveBeenCalled();
        expect(Linking.openURL).not.toHaveBeenCalled();
      } finally {
        os.restore();
      }
    });

    it("opens the release page on iOS", async () => {
      const os = jest.replaceProperty(Platform, "OS", "ios");
      try {
        const { getByTestId, getByText } = await renderScreen();
        await press(getByTestId("app-update-check-button"));
        expect(getByText("Open release page")).toBeTruthy();

        await press(getByTestId("app-update-install-button"));

        expect(Linking.openURL).toHaveBeenCalledWith(pageUrl);
        expect(IntentLauncher.startActivityAsync).not.toHaveBeenCalled();
        expect(getByTestId("app-update-install-result").props.children).toContain(
          "TestFlight"
        );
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
      const { getByTestId, queryByTestId } = await renderScreen();

      await press(getByTestId("app-update-check-button"));

      expect(getByTestId("app-update-status").props.children).toBe(text);
      expect(queryByTestId("app-update-install-button")).toBeNull();
      expect(queryByTestId("app-update-ota-button")).toBeNull();
    });

    it("checks for an app update without a paired PC", async () => {
      (providerModule.useConnection as jest.Mock).mockReturnValue({
        state: "unpaired",
        pairing: null,
        server: null,
        meResponse: null,
        recentErrors: [],
        transport: null,
        unpair: mockUnpair,
      });
      const { getByTestId, queryByTestId } = await renderScreen();

      await press(getByTestId("app-update-check-button"));

      expect(getByTestId("app-update-latest")).toBeTruthy();
      expect(queryByTestId("pc-update-section")).toBeNull();
    });

    it("applies an OTA update when expo-updates is enabled", async () => {
      mockOta.isEnabled = true;
      mockOta.checkForUpdateAsync.mockResolvedValue({ isAvailable: true });
      mockOta.fetchUpdateAsync.mockResolvedValue({ isNew: true });
      mockOta.reloadAsync.mockResolvedValue(undefined);
      const { getByTestId } = await renderScreen();

      await press(getByTestId("app-update-check-button"));
      await press(getByTestId("app-update-ota-button"));

      expect(mockOta.reloadAsync).toHaveBeenCalledTimes(1);
      expect(getByTestId("app-update-ota-result").props.children).toContain("restart");
    });

    it("keeps one pending check across a locale switch and shows it translated", async () => {
      let finish!: (response: Response) => void;
      fetchSpy.mockImplementation(
        () =>
          new Promise((resolve) => {
            finish = resolve;
          })
      );
      const { getByTestId } = await renderScreen();
      await press(getByTestId("app-update-check-button"));

      await press(getByTestId("language-button-vi"));
      await act(async () => {
        finish(reply(release));
      });

      expect(fetchSpy).toHaveBeenCalledTimes(1);
      expect(getByTestId("app-update-status").props.children).toBe("Có version app mới.");

      await press(getByTestId("language-button-en"));
      expect(getByTestId("app-update-status").props.children).toBe(
        "A new app version is available."
      );
      expect(fetchSpy).toHaveBeenCalledTimes(1);
    });
  });
});

import React from "react";
import { render, fireEvent, waitFor, act, cleanup } from "@testing-library/react-native";
import * as Clipboard from "expo-clipboard";
import { useRouter } from "expo-router";
import * as Linking from "expo-linking";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { SettingsScreen } from "../SettingsScreen";
import * as providerModule from "../../../connection/provider";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { I18nProvider, LOCALE_STORAGE_KEY } from "../../../i18n";

jest.mock("expo-clipboard", () => ({
  setStringAsync: jest.fn().mockResolvedValue(true),
}));

jest.mock("expo-linking", () => ({
  openURL: jest.fn(),
}));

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
});

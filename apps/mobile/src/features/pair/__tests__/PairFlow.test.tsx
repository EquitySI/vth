import React from "react";
import { render, fireEvent, waitFor, act, cleanup } from "@testing-library/react-native";
import { PairScreen } from "../PairScreen";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { useConnection } from "../../../connection/provider";
import { useRouter, useLocalSearchParams } from "expo-router";
import * as Linking from "expo-linking";
import { useCameraPermissions } from "expo-camera";

jest.mock("expo-router", () => ({
  useRouter: jest.fn(),
  useLocalSearchParams: jest.fn(),
}));

jest.mock("../../../connection/provider", () => ({
  useConnection: jest.fn(),
}));

jest.mock("expo-camera", () => {
  const ReactActual = jest.requireActual("react");
  const { View: ViewActual } = jest.requireActual("react-native");
  function MockCamera({ testID, onBarcodeScanned, ...props }: any) {
    return ReactActual.createElement(ViewActual, {
      testID: testID || "camera-view",
      accessibilityLabel: "CameraView",
      ...props,
      onResponderRelease: () => onBarcodeScanned?.({ data: "mock-url" }),
    });
  }
  return {
    __esModule: true,
    default: { CameraView: MockCamera },
    CameraView: MockCamera,
    useCameraPermissions: jest.fn(),
  };
});

jest.mock("expo-linking", () => {
  let listeners: ((event: { url: string }) => void)[] = [];
  return {
    getInitialURL: jest.fn().mockResolvedValue(null),
    addEventListener: jest.fn((type: string, handler: (event: { url: string }) => void) => {
      listeners.push(handler);
      return {
        remove: () => {
          listeners = listeners.filter((l) => l !== handler);
        },
      };
    }),
    openSettings: jest.fn().mockResolvedValue(undefined),
    __triggerUrl: (url: string) => {
      for (const listener of listeners) {
        listener({ url });
      }
    },
    __clearListeners: () => {
      listeners = [];
    },
  };
});

describe("PairScreen QR Scanning and Deep Link Flow (Issue #51)", () => {
  jest.setTimeout(15000);

  const mockRouter = {
    replace: jest.fn(),
    push: jest.fn(),
  };

  const mockPair = jest.fn().mockResolvedValue(undefined);

  afterEach(async () => {
    await cleanup();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    (useRouter as jest.Mock).mockReturnValue(mockRouter);
    (useLocalSearchParams as jest.Mock).mockReturnValue({});
    (useConnection as jest.Mock).mockReturnValue({
      pair: mockPair,
      pairing: null,
      state: "unpaired",
    });
    (useCameraPermissions as jest.Mock).mockReturnValue([
      { granted: true, canAskAgain: true, status: "granted" },
      jest.fn(),
    ]);
    (Linking.getInitialURL as jest.Mock).mockResolvedValue(null);
    (Linking as any).__clearListeners();
  });

  const renderScreen = async () => {
    return await render(
      <ThemeProvider>
        <PairScreen />
      </ThemeProvider>
    );
  };

  it("lands on confirm step when QR code is scanned; nothing sent before confirm", async () => {
    const { getByTestId, getByText } = await renderScreen();

    // Verify initially in scanner mode
    const cameraView = getByTestId("camera-view");
    expect(cameraView).toBeTruthy();

    // Simulate scanning a valid QR code
    const validUrl =
      "vtpair://192.168.1.50:8765?code=ABCD-EFGH&name=Office%20PC";

    // Trigger URL via Linking/Scan
    await act(async () => {
      (Linking as any).__triggerUrl(validUrl);
    });

    await waitFor(() => {
      // Should now be on Confirm Pairing step
      expect(getByText("Confirm Pairing")).toBeTruthy();
    });

    // Server Name from link
    expect(getByTestId("confirm-server-name").props.children).toBe("Office PC");
    // Server Address
    expect(getByTestId("confirm-address").props.children).toBe(
      "192.168.1.50:8765"
    );
    // Encryption badge is shown
    expect(getByText("LAN, not encrypted")).toBeTruthy();

    // Crucial check: nothing sent before user confirms!
    expect(mockPair).not.toHaveBeenCalled();

    // User confirms
    const confirmBtn = getByTestId("btn-confirm-pair");
    await act(async () => {
      fireEvent.press(confirmBtn);
    });

    await waitFor(() => {
      expect(mockPair).toHaveBeenCalledWith(
        {
          scheme: "http",
          host: "192.168.1.50",
          port: 8765,
          fp: undefined,
        },
        "ABCDEFGH",
        expect.any(String),
        expect.any(String)
      );
      expect(mockRouter.replace).toHaveBeenCalledWith("/(tabs)");
    });
  });

  it("lands on confirm step when opened via cold start route param", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({
      link: "vtpair://[::1]:8765?code=il10-cdef&name=Local%20PC",
    });

    const { getByText, getByTestId } = await renderScreen();

    await waitFor(() => {
      expect(getByText("Confirm Pairing")).toBeTruthy();
    });

    expect(getByTestId("confirm-server-name").props.children).toBe("Local PC");
    expect(getByTestId("confirm-address").props.children).toBe("::1:8765");
    // Loopback badge
    expect(getByText("Loopback")).toBeTruthy();

    // Nothing was sent yet
    expect(mockPair).not.toHaveBeenCalled();

    // Clicking back returns to form
    const backBtn = getByTestId("btn-confirm-back");
    fireEvent.press(backBtn);

    await waitFor(() => {
      expect(getByTestId("camera-view")).toBeTruthy();
    });
  });

  it("lands on confirm step when opened via cold start Linking.getInitialURL()", async () => {
    (Linking.getInitialURL as jest.Mock).mockResolvedValue(
      "vtpair://10.0.0.5:8765?code=ABCD-EFGH&name=DevStation"
    );

    const { getByText, getByTestId } = await renderScreen();

    await waitFor(() => {
      expect(getByText("Confirm Pairing")).toBeTruthy();
    });

    expect(getByTestId("confirm-server-name").props.children).toBe("DevStation");
    expect(getByTestId("confirm-address").props.children).toBe("10.0.0.5:8765");
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("lands on confirm step when link is opened while app is already running (warm start)", async () => {
    const { getByText, getByTestId } = await renderScreen();

    // App is running on scanner
    expect(getByTestId("camera-view")).toBeTruthy();

    // Warm link arrives
    await act(async () => {
      (Linking as any).__triggerUrl(
        "vtpair://mypc.local:8765?code=ABCD-EFGH&name=Laptop"
      );
    });

    await waitFor(() => {
      expect(getByText("Confirm Pairing")).toBeTruthy();
    });

    expect(getByTestId("confirm-server-name").props.children).toBe("Laptop");
    expect(getByTestId("confirm-address").props.children).toBe("mypc.local:8765");
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("accepts a link with fp and pairs over HTTPS after the fingerprint is confirmed", async () => {
    const hash =
      "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    (useLocalSearchParams as jest.Mock).mockReturnValue({
      link: `vtpair://host:8765?code=ABCDEFGH&fp=${hash}`,
    });

    const { getByText, getByTestId } = await renderScreen();

    await waitFor(() => {
      expect(getByText("Confirm Pairing")).toBeTruthy();
    });

    expect(getByText("Encrypted, not pinned")).toBeTruthy();
    expect(getByTestId("tls-fingerprint")).toBeTruthy();
    expect(mockPair).not.toHaveBeenCalled();

    // The pin must be confirmed before the pairing request is sent.
    await act(async () => {
      fireEvent.press(getByTestId("btn-confirm-pair"));
    });
    expect(mockPair).not.toHaveBeenCalled();

    await act(async () => {
      fireEvent.press(getByTestId("tls-fingerprint-confirm"));
    });
    await act(async () => {
      fireEvent.press(getByTestId("btn-confirm-pair"));
    });

    await waitFor(() => {
      expect(mockPair).toHaveBeenCalledWith(
        {
          scheme: "https",
          host: "host",
          port: 8765,
          fp: hash,
        },
        "ABCDEFGH",
        expect.any(String),
        expect.any(String)
      );
    });
  });

  it("refuses an invalid link and shows invalid link message", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({
      link: "http://malicious-site.com:8765?code=ABCDEFGH",
    });

    const { queryByText, getByTestId } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("pair-error").props.children).toBe(
        "This is not a Vector Trading Harness pairing link"
      );
    });

    // Does NOT land on confirm step
    expect(queryByText("Confirm Pairing")).toBeNull();
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("permission denied shows the denied state and the manual form is reachable", async () => {
    (useCameraPermissions as jest.Mock).mockReturnValue([
      { granted: false, canAskAgain: false, status: "denied" },
      jest.fn(),
    ]);

    const { getByText, getByTestId } = await renderScreen();

    // Displays camera permission denied text
    await waitFor(() => {
      expect(getByText("Camera access is off.")).toBeTruthy();
      expect(getByText("Open settings")).toBeTruthy();
    });

    const typeInsteadBtn = getByText("Type the code instead");
    expect(typeInsteadBtn).toBeTruthy();

    // Click "Type the code instead" -> manual form is reachable
    fireEvent.press(typeInsteadBtn);

    await waitFor(() => {
      expect(getByText("Manual Pairing")).toBeTruthy();
      expect(getByTestId("input-host")).toBeTruthy();
      expect(getByTestId("input-port")).toBeTruthy();
      expect(getByTestId("input-code")).toBeTruthy();
    });

    // Verify "Scan QR Code" button switches back to scanner
    const scanBtn = getByTestId("btn-switch-scan");
    expect(scanBtn).toBeTruthy();
    fireEvent.press(scanBtn);

    await waitFor(() => {
      expect(getByText("Camera access is off.")).toBeTruthy();
    });
  });
});

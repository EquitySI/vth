import React from "react";
import { render, fireEvent, waitFor, cleanup } from "@testing-library/react-native";
import { Scanner } from "../Scanner";
import { useCameraPermissions } from "expo-camera";
import * as Linking from "expo-linking";
import { ThemeProvider } from "../../../theme/ThemeProvider";

jest.mock("expo-camera", () => {
  const ReactActual = jest.requireActual("react");
  const { View } = jest.requireActual("react-native");
  function MockCamera({ testID, onBarcodeScanned, ...props }: any) {
    return ReactActual.createElement(View, {
      testID,
      accessibilityLabel: "CameraView",
      ...props,
      onResponderRelease: () => onBarcodeScanned?.({ data: "mock-qr-data" }),
    });
  }
  return {
    __esModule: true,
    default: { CameraView: MockCamera },
    CameraView: MockCamera,
    useCameraPermissions: jest.fn(),
  };
});

jest.mock("expo-linking", () => ({
  openSettings: jest.fn().mockResolvedValue(undefined),
}));

describe("Scanner component (Issue #51)", () => {
  jest.setTimeout(15000);

  const mockOnScan = jest.fn();
  const mockOnTypeInstead = jest.fn();
  const mockRequestPermission = jest.fn().mockResolvedValue({ granted: true });

  afterEach(async () => {
    await cleanup();
  });

  beforeEach(() => {
    jest.clearAllMocks();
  });

  const renderScanner = async () => {
    return await render(
      <ThemeProvider>
        <Scanner onScan={mockOnScan} onTypeInstead={mockOnTypeInstead} />
      </ThemeProvider>
    );
  };

  it("shows denied state with Camera access is off and required buttons when permission is denied", async () => {
    (useCameraPermissions as jest.Mock).mockReturnValue([
      { granted: false, canAskAgain: false, status: "denied" },
      mockRequestPermission,
    ]);

    const { getByText } = await renderScanner();
    await waitFor(() => expect(getByText("Camera access is off.")).toBeTruthy());

    const typeBtn = getByText("Type the code instead");
    expect(typeBtn).toBeTruthy();
    fireEvent.press(typeBtn);
    await waitFor(() => expect(mockOnTypeInstead).toHaveBeenCalledTimes(1));

    const settingsBtn = getByText("Open settings");
    expect(settingsBtn).toBeTruthy();
    fireEvent.press(settingsBtn);
    await waitFor(() => expect(Linking.openSettings).toHaveBeenCalledTimes(1));
  }, 15000);

  it("renders CameraView and fires onScan when permission is granted", async () => {
    (useCameraPermissions as jest.Mock).mockReturnValue([
      { granted: true, canAskAgain: true, status: "granted" },
      mockRequestPermission,
    ]);

    const { getByTestId, getByText } = await renderScanner();
    await waitFor(() => expect(getByTestId("camera-view")).toBeTruthy());

    const cameraView = getByTestId("camera-view");
    fireEvent(cameraView, "responderRelease");
    await waitFor(() => expect(mockOnScan).toHaveBeenCalledWith("mock-qr-data"));

    const typeBtn = getByText("Type the code instead");
    fireEvent.press(typeBtn);
    await waitFor(() => expect(mockOnTypeInstead).toHaveBeenCalled());
  }, 15000);

  it("shows prompt and requests permission when canAskAgain is true", async () => {
    (useCameraPermissions as jest.Mock).mockReturnValue([
      { granted: false, canAskAgain: true, status: "undetermined" },
      mockRequestPermission,
    ]);

    const { getByText } = await renderScanner();
    await waitFor(() => expect(getByText("Camera permission is required to scan the pairing QR code.")).toBeTruthy());
    await waitFor(() => expect(getByText("Grant Permission")).toBeTruthy());

    const grantBtn = getByText("Grant Permission");
    fireEvent.press(grantBtn);
    expect(mockRequestPermission).toHaveBeenCalled();
  }, 15000);
});

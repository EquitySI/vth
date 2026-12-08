import React from "react";
import { render, fireEvent, cleanup, act } from "@testing-library/react-native";
import { ConfirmPair } from "../ConfirmPair";
import { ThemeProvider } from "../../../theme/ThemeProvider";

const FP = "0123456789abcdef".repeat(4);

async function renderConfirm(target: {
  scheme: "http" | "https";
  host: string;
  port: number;
  fp?: string;
}) {
  const onConfirm = jest.fn();
  const onBack = jest.fn();
  const view = await render(
    <ThemeProvider>
      <ConfirmPair
        target={target}
        code="ABCD-EFGH"
        deviceName="Test Phone"
        onDeviceNameChange={jest.fn()}
        publicAck={false}
        onPublicAck={jest.fn()}
        onConfirm={onConfirm}
        onBack={onBack}
        isLoading={false}
        error={null}
      />
    </ThemeProvider>
  );
  return { ...view, onConfirm, onBack };
}

describe("ConfirmPair TLS fingerprint (Spec 30 Sections 6.7 and 12.8)", () => {
  afterEach(() => {
    cleanup();
  });

  it("shows the pin, requires confirmation, and then pairs", async () => {
    const { getByTestId, getByText, onConfirm } = await renderConfirm({
      scheme: "https",
      host: "192.168.1.20",
      port: 8765,
      fp: FP,
    });

    expect(getByText("Encrypted, not pinned")).toBeTruthy();
    expect(getByTestId("tls-fingerprint").props.children).toBe(
      FP.match(/.{1,8}/g)!.join(" ")
    );

    fireEvent.press(getByTestId("btn-confirm-pair"));
    expect(onConfirm).not.toHaveBeenCalled();

    await act(async () => {
      fireEvent.press(getByTestId("tls-fingerprint-confirm"));
    });
    await act(async () => {
      fireEvent.press(getByTestId("btn-confirm-pair"));
    });
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("refuses to confirm an HTTPS target without a valid pin", async () => {
    const { getByTestId, getByText, onConfirm } = await renderConfirm({
      scheme: "https",
      host: "192.168.1.20",
      port: 8765,
      fp: "not-a-pin",
    });

    expect(
      getByText("This encrypted link has no valid certificate fingerprint.")
    ).toBeTruthy();
    await act(async () => {
      fireEvent.press(getByTestId("tls-fingerprint-confirm"));
    });
    await act(async () => {
      fireEvent.press(getByTestId("btn-confirm-pair"));
    });
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("keeps the plain HTTP confirm flow", async () => {
    const { getByTestId, queryByTestId, onConfirm } = await renderConfirm({
      scheme: "http",
      host: "192.168.1.20",
      port: 8765,
    });

    expect(queryByTestId("tls-fingerprint")).toBeNull();
    fireEvent.press(getByTestId("btn-confirm-pair"));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});

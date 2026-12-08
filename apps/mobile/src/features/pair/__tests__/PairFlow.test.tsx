import React from "react";
import { render, fireEvent, waitFor, act, cleanup } from "@testing-library/react-native";
import { PairScreen } from "../PairScreen";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { useConnection } from "../../../connection/provider";
import { RemoteError } from "../../../api/errors";
import { useRouter, useLocalSearchParams } from "expo-router";
import * as Linking from "expo-linking";

jest.mock("expo-router", () => ({
  useRouter: jest.fn(),
  useLocalSearchParams: jest.fn(),
}));

jest.mock("../../../connection/provider", () => ({
  useConnection: jest.fn(),
}));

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

const FP = "0123456789abcdef".repeat(4);

describe("Pair screen: address and typed code (Spec 30 section 12.8)", () => {
  jest.setTimeout(15000);

  const mockRouter = { replace: jest.fn(), push: jest.fn() };
  const mockPair = jest.fn();
  let screen: Awaited<ReturnType<typeof render>>;

  afterEach(async () => {
    jest.useRealTimers();
    await cleanup();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    mockPair.mockReset().mockResolvedValue(undefined);
    (useRouter as jest.Mock).mockReturnValue(mockRouter);
    (useLocalSearchParams as jest.Mock).mockReturnValue({});
    (useConnection as jest.Mock).mockReturnValue({
      pair: mockPair,
      pairing: null,
      state: "unpaired",
    });
    (Linking.getInitialURL as jest.Mock).mockResolvedValue(null);
    (Linking as any).__clearListeners();
  });

  const open = async () => {
    screen = await render(
      <ThemeProvider>
        <PairScreen />
      </ThemeProvider>
    );
    return screen;
  };

  const type = async (testID: string, text: string) => {
    await act(async () => {
      fireEvent.changeText(screen.getByTestId(testID), text);
    });
  };

  const press = async (testID: string) => {
    await act(async () => {
      fireEvent.press(screen.getByTestId(testID));
    });
  };

  const value = (testID: string) => screen.getByTestId(testID).props.value;

  const enter = async (address: string, code: string) => {
    await type("input-address", address);
    await type("input-code", code);
    await press("btn-next");
  };

  it("opens with the two fields, the device name and Next, and no camera", async () => {
    await open();

    expect(screen.getByText("Pair with a PC")).toBeTruthy();
    expect(screen.getByText("Address shown on your PC")).toBeTruthy();
    expect(screen.getByText("Code")).toBeTruthy();
    expect(value("input-device-name")).toBeTruthy();
    expect(screen.queryByText(/QR|camera/i)).toBeNull();
  });

  it("puts the dash in the code and goes on at the eighth character", async () => {
    await open();
    await type("input-address", "100.101.102.103:8765");
    await type("input-code", "abcd-efg");

    expect(value("input-code")).toBe("ABCD-EFG");
    await press("btn-next");
    expect(screen.queryByTestId("btn-confirm-pair")).toBeNull();

    await type("input-code", "abcdefgh");
    expect(value("input-code")).toBe("ABCD-EFGH");
    await press("btn-next");
    expect(screen.getByTestId("btn-confirm-pair")).toBeTruthy();
  });

  it("sends nothing before Pair, then sends the 8 characters to the confirmed address", async () => {
    await open();
    await type("input-device-name", "  Alex's phone ");
    await enter("http://100.101.102.103:8765/pair", "abcd-efgh");

    expect(screen.getByText("Check that this is the address on your PC")).toBeTruthy();
    expect(screen.getByTestId("confirm-server-name").props.children).toBe("100.101.102.103");
    expect(screen.getByTestId("confirm-address").props.children).toBe("100.101.102.103:8765");
    expect(screen.getByText("VPN")).toBeTruthy();
    expect(mockPair).not.toHaveBeenCalled();

    await press("btn-confirm-pair");

    expect(mockPair).toHaveBeenCalledTimes(1);
    expect(mockPair).toHaveBeenCalledWith(
      { scheme: "http", host: "100.101.102.103", port: 8765, fp: undefined },
      "ABCDEFGH",
      "Alex's phone",
      expect.any(String)
    );
    expect(mockRouter.replace).toHaveBeenCalledWith("/(tabs)");
  });

  it("locks the confirm step while the request is on its way", async () => {
    let answer: () => void = () => {};
    mockPair.mockReturnValue(new Promise<void>((resolve) => (answer = resolve)));
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press("btn-confirm-pair");
    await press("btn-confirm-pair");
    await press("btn-confirm-back");

    expect(mockPair).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("confirm-device-name").props.editable).toBe(false);
    await act(async () => answer());
  });

  it("goes back to the form with what was typed", async () => {
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press("btn-confirm-back");

    expect(value("input-address")).toBe("10.0.0.5:8765");
    expect(value("input-code")).toBe("ABCD-EFGH");
  });

  it.each([
    ["the pc", "This is not the address shown on your PC"],
    [
      "https://10.0.0.5:8765/pair",
      "Open the link from the PC's pair page so the app gets the certificate fingerprint",
    ],
  ])("refuses %j under the address field and sends nothing", async (address, message) => {
    await open();
    await enter(address, "ABCDEFGH");

    expect(screen.getByTestId("input-address-error").props.children).toBe(message);
    expect(screen.queryByTestId("btn-confirm-pair")).toBeNull();
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("clears a wrong, used or expired code and says so under it", async () => {
    mockPair.mockRejectedValue(new RemoteError("PAIR_CODE_INVALID", "invalid pairing code"));
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press("btn-confirm-pair");

    expect(screen.getByTestId("input-code-error").props.children).toBe(
      "The code is wrong, used or expired. Make a new one on the PC."
    );
    expect(value("input-code")).toBe("");
    expect(value("input-address")).toBe("10.0.0.5:8765");
    expect(mockRouter.replace).not.toHaveBeenCalled();
  });

  it("counts a rate limit down and keeps Pair off until 0", async () => {
    jest.useFakeTimers();
    mockPair.mockRejectedValueOnce(
      new RemoteError("PAIR_RATE_LIMITED", "locked", 429, {}, 3)
    );
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press("btn-confirm-pair");

    expect(screen.getByText("Too many wrong codes. Try again in 3 s.")).toBeTruthy();
    await press("btn-confirm-pair");
    // The lock outlasts a step back.
    await press("btn-confirm-back");
    await press("btn-next");
    await press("btn-confirm-pair");
    expect(mockPair).toHaveBeenCalledTimes(1);

    await act(async () => {
      jest.advanceTimersByTime(1000);
    });
    expect(screen.getByText("Too many wrong codes. Try again in 2 s.")).toBeTruthy();
    await act(async () => {
      jest.advanceTimersByTime(1000);
    });
    await act(async () => {
      jest.advanceTimersByTime(1000);
    });
    expect(screen.queryByTestId("confirm-locked")).toBeNull();

    await press("btn-confirm-pair");
    expect(mockPair).toHaveBeenCalledTimes(2);
  });

  it.each(["NETWORK", "TIMEOUT"] as const)("names the address on a %s error", async (kind) => {
    mockPair.mockRejectedValue(new RemoteError(kind, "request failed"));
    await open();
    await enter("[fd7a:115c:a1e0::1]:8765", "ABCDEFGH");
    await press("btn-confirm-pair");

    expect(screen.getByTestId("confirm-error").props.children).toBe(
      "Cannot reach [fd7a:115c:a1e0::1]:8765. Is vth serve --remote running, and is this " +
        "phone on the same network or VPN?"
    );
  });

  it("shows the server's message for a refused field", async () => {
    mockPair.mockRejectedValue(
      new RemoteError("INVALID_REQUEST", "device_name must be 1 to 64 characters")
    );
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press("btn-confirm-pair");

    expect(screen.getByTestId("confirm-error").props.children).toBe(
      "device_name must be 1 to 64 characters"
    );
  });

  it("prefills the address from a route link and asks for the code", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({
      link: "vtpair://[::1]:8765?code=ABCD-EFGH&name=Local%20PC",
    });
    await open();

    expect(value("input-address")).toBe("vtpair://[::1]:8765?code=ABCD-EFGH&name=Local%20PC");
    // The code of an older PC's link is ignored: the person types it.
    expect(value("input-code")).toBe("");
    await type("input-code", "ABCDEFGH");
    await press("btn-next");

    expect(screen.getByTestId("confirm-server-name").props.children).toBe("Local PC");
    expect(screen.getByTestId("confirm-address").props.children).toBe("[::1]:8765");
    expect(screen.getByText("Loopback")).toBeTruthy();
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("prefills the address from the link that started the app", async () => {
    (Linking.getInitialURL as jest.Mock).mockResolvedValue(
      "vtpair://10.0.0.5:8765?name=DevStation"
    );
    await open();

    await waitFor(() => {
      expect(value("input-address")).toBe("vtpair://10.0.0.5:8765?name=DevStation");
    });
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("never carries a typed code to the address of a later link", async () => {
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");

    await act(async () => {
      (Linking as any).__triggerUrl("vtpair://203.0.113.9:8765?name=workstation");
    });

    expect(screen.queryByTestId("btn-confirm-pair")).toBeNull();
    expect(value("input-address")).toBe("vtpair://203.0.113.9:8765?name=workstation");
    expect(value("input-code")).toBe("");
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("refuses an invalid app link", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({
      link: "http://malicious-site.example:8765/pair",
    });
    await open();

    expect(screen.getByTestId("input-address-error").props.children).toBe(
      "This is not a Vector Trading Harness pairing link"
    );
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("asks for the 'not encrypted' tick before pairing with a public address", async () => {
    await open();
    await enter("203.0.113.9:8765", "ABCDEFGH");
    await press("btn-confirm-pair");
    expect(mockPair).not.toHaveBeenCalled();

    await press("public-ack");
    await press("btn-confirm-pair");
    expect(mockPair).toHaveBeenCalledTimes(1);
  });

  it("pairs over HTTPS from an app link after the fingerprint is confirmed", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({
      link: `vtpair://host:8765?name=pc&fp=${FP}`,
    });
    await open();
    await type("input-code", "ABCDEFGH");
    await press("btn-next");

    expect(screen.getByText("Encrypted, not pinned")).toBeTruthy();
    expect(screen.getByTestId("tls-fingerprint")).toBeTruthy();
    await press("btn-confirm-pair");
    expect(mockPair).not.toHaveBeenCalled();

    await press("tls-fingerprint-confirm");
    await press("btn-confirm-pair");
    expect(mockPair).toHaveBeenCalledWith(
      { scheme: "https", host: "host", port: 8765, fp: FP },
      "ABCDEFGH",
      expect.any(String),
      expect.any(String)
    );
  });

  it("says which pairing a new one replaces", async () => {
    (useConnection as jest.Mock).mockReturnValue({
      pair: mockPair,
      pairing: { serverName: "old-pc" },
      state: "connected",
    });
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");

    expect(screen.getByText(/old-pc/)).toBeTruthy();
  });
});

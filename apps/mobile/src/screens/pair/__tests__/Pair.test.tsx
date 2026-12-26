import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import * as Linking from "expo-linking";
import { useLocalSearchParams, useRouter } from "expo-router";
import { RemoteError } from "../../../api/errors";
import { pairedRow } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { Pair } from "../Pair";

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
    addEventListener: jest.fn((_type: string, handler: (event: { url: string }) => void) => {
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

const GONE = { deviceId: "dv_1", serverName: "workstation", host: "10.0.0.5", port: 8765, pairedAt: "2026-12-01T09:00:00Z" };
const FP = "0123456789abcdef".repeat(4);

describe("Pair screen: address and typed code (Spec 30 section 12.8)", () => {
  jest.setTimeout(15000);

  const mockRouter = { replace: jest.fn(), push: jest.fn() };
  const mockPair = jest.fn();
  const mockOpen = jest.fn();
  const connected = (over: object = {}) => ({ pair: mockPair, open: mockOpen, known: () => null, pairing: null, computer: null, state: "unpaired", computers: [], ...over });

  afterEach(async () => {
    jest.useRealTimers();
    await cleanup();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    mockPair.mockReset().mockResolvedValue({ id: "c_1", name: "workstation" });
    mockOpen.mockReset().mockResolvedValue(undefined);
    (useRouter as jest.Mock).mockReturnValue(mockRouter);
    (useLocalSearchParams as jest.Mock).mockReturnValue({});
    (useConnection as jest.Mock).mockReturnValue(connected());
    (Linking.getInitialURL as jest.Mock).mockResolvedValue(null);
    (Linking as unknown as { __clearListeners: () => void }).__clearListeners();
  });

  const open = () => renderIn(<Pair />);
  const field = (label: string) => screen.getByLabelText(label);
  const type = async (label: string, text: string) => {
    await fireEvent.changeText(field(label), text);
  };
  const press = async (name: string) => {
    await fireEvent.press(screen.getByRole("button", { name }));
  };
  const tick = async (label: string) => {
    await fireEvent.press(screen.getByRole("checkbox", { name: new RegExp(label) }));
  };
  const enter = async (address: string, code: string) => {
    await type("Address shown on your PC", address);
    await type("Code", code);
    await press("Next");
  };
  const PAIR = "Pair";

  it("opens with the two fields, the device name and Next, and no camera", async () => {
    await open();

    expect(screen.getByText("Pair with a PC")).toBeTruthy();
    expect(field("Address shown on your PC")).toBeTruthy();
    expect(field("Code")).toBeTruthy();
    expect(field("Name of this phone").props.value).toBeTruthy();
    expect(screen.getByRole("button", { name: "Next" })).toBeTruthy();
    expect(screen.queryByText(/QR|camera/i)).toBeNull();
  });

  it("puts the dash in the code and goes on at the eighth character", async () => {
    await open();
    await type("Address shown on your PC", "100.101.102.103:8765");
    await type("Code", "abcd-efg");

    expect(field("Code").props.value).toBe("ABCD-EFG");
    await press("Next");
    expect(screen.queryByRole("button", { name: PAIR })).toBeNull();

    await type("Code", "abcdefgh");
    expect(field("Code").props.value).toBe("ABCD-EFGH");
    await press("Next");
    expect(screen.getByRole("button", { name: PAIR })).toBeTruthy();
  });

  it("sends nothing before Pair, then sends the 8 characters to the confirmed address", async () => {
    await open();
    await type("Name of this phone", "  Alex's phone ");
    await enter("http://100.101.102.103:8765/pair", "abcd-efgh");

    expect(screen.getByText("Check that this is the address on your PC")).toBeTruthy();
    expect(screen.getByText("100.101.102.103:8765")).toBeTruthy();
    expect(screen.getByText("VPN")).toBeTruthy();
    expect(screen.getByText("ABCD-EFGH")).toBeTruthy();
    expect(screen.getByText("Nothing has been sent yet. Pair sends the code to this address only.")).toBeTruthy();
    expect(mockPair).not.toHaveBeenCalled();

    await press(PAIR);

    expect(mockPair).toHaveBeenCalledTimes(1);
    expect(mockPair).toHaveBeenCalledWith(
      { scheme: "http", host: "100.101.102.103", port: 8765, fp: undefined },
      "ABCDEFGH",
      "Alex's phone",
      expect.any(String),
      expect.any(AbortSignal),
    );
    // The last step stays until the person goes on.
    expect(screen.getByText("Paired with workstation")).toBeTruthy();
    expect(mockRouter.replace).not.toHaveBeenCalled();
    await press("Open the Feed");
    expect(mockOpen).toHaveBeenCalledWith("c_1");
    expect(mockRouter.replace).toHaveBeenCalledWith("/(tabs)");
  });

  it("locks the confirm step while the request is on its way", async () => {
    let answer: (paired: { id: string; name: string }) => void = () => undefined;
    mockPair.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press(PAIR);
    await press(PAIR);
    await press("Change the address or the code");

    expect(mockPair).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Pairing with the PC...")).toBeTruthy();
    expect(field("Name of this phone").props.editable).toBe(false);
    expect(screen.getByRole("button", { name: "Change the address or the code" })).toBeDisabled();
    await act(async () => answer({ id: "c_1", name: "workstation" }));
  });

  it("goes back to the form with what was typed", async () => {
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press("Change the address or the code");

    expect(field("Address shown on your PC").props.value).toBe("10.0.0.5:8765");
    expect(field("Code").props.value).toBe("ABCD-EFGH");
  });

  it.each([
    ["the pc", "This is not the address the computer shows"],
    [
      "https://10.0.0.5:8765/pair",
      "Open the link from the computer's pair page so the app gets the certificate fingerprint",
    ],
  ])("refuses %j under the address field and sends nothing", async (address, message) => {
    await open();
    await enter(address, "ABCDEFGH");

    expect(screen.getByText(message)).toBeTruthy();
    expect(screen.queryByRole("button", { name: PAIR })).toBeNull();
    expect(mockPair).not.toHaveBeenCalled();
  });

  it.each([
    [{ answer: "PAIR_CODE_WRONG", tries_left: 4 }, "This code is wrong. Check it on the computer and type it again. 4 tries left."],
    [{ answer: "PAIR_CODE_WRONG", tries_left: 0 }, "This code is wrong. Check it on the computer and type it again."],
    [{ answer: "PAIR_CODE_USED", tries_left: 4 }, "This code was used already. Make a new one on the computer."],
    [{ answer: "PAIR_CODE_EXPIRED", tries_left: 4 }, "This code has expired. Make a new one on the computer."],
    // A computer with an older version does not say which.
    [{}, "The code is wrong, used or expired. Make a new one on the computer."],
  ])("clears a code that did not work and says why under it: %j", async (details, message) => {
    mockPair.mockRejectedValue(new RemoteError("PAIR_CODE_INVALID", "invalid pairing code", 401, details as never));
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press(PAIR);

    expect(screen.getByText(message)).toBeTruthy();
    expect(field("Code").props.value).toBe("");
    expect(field("Address shown on your PC").props.value).toBe("10.0.0.5:8765");
    expect(mockRouter.replace).not.toHaveBeenCalled();
  });

  it("counts a rate limit down and keeps Pair off until 0", async () => {
    jest.useFakeTimers();
    mockPair.mockRejectedValueOnce(new RemoteError("PAIR_RATE_LIMITED", "locked", 429, {}, 3));
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press(PAIR);

    expect(screen.getByText("Try again in 3 s.")).toBeTruthy();
    expect(screen.getByRole("button", { name: PAIR })).toBeDisabled();
    // The lock outlasts a step back.
    await press("Change the address or the code");
    await press("Next");
    expect(screen.getByRole("button", { name: PAIR })).toBeDisabled();
    expect(mockPair).toHaveBeenCalledTimes(1);

    await act(async () => {
      jest.advanceTimersByTime(1000);
    });
    expect(screen.getByText("Try again in 2 s.")).toBeTruthy();
    await act(async () => {
      jest.advanceTimersByTime(2000);
    });
    expect(screen.queryByText(/Too many wrong codes/)).toBeNull();

    await press(PAIR);
    expect(mockPair).toHaveBeenCalledTimes(2);
  });

  it.each(["NETWORK", "TIMEOUT"] as const)("names the address on a %s error", async (kind) => {
    mockPair.mockRejectedValue(new RemoteError(kind, "request failed"));
    await open();
    await enter("[fd7a:115c:a1e0::1]:8765", "ABCDEFGH");
    await press(PAIR);

    expect(screen.getByText("Cannot reach [fd7a:115c:a1e0::1]:8765.")).toBeTruthy();
  });

  it("shows the server's message for a refused field", async () => {
    mockPair.mockRejectedValue(new RemoteError("INVALID_REQUEST", "device_name must be 1 to 64 characters", 422));
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press(PAIR);

    expect(screen.getByText("The computer did not accept the pairing")).toBeTruthy();
    expect(screen.getByText("device_name must be 1 to 64 characters")).toBeTruthy();
  });

  it("prefills the address from a route link and asks for the code", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({
      link: "vtpair://[::1]:8765?code=ABCD-EFGH&name=Local%20PC",
    });
    await open();

    expect(field("Address shown on your PC").props.value).toBe("vtpair://[::1]:8765?code=ABCD-EFGH&name=Local%20PC");
    // The code of an older PC's link is ignored: the person types it.
    expect(field("Code").props.value).toBe("");
    await type("Code", "ABCDEFGH");
    await press("Next");

    expect(screen.getByText("Local PC")).toBeTruthy();
    expect(screen.getByText("[::1]:8765")).toBeTruthy();
    expect(screen.getByText("Loopback")).toBeTruthy();
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("prefills the address from the link that started the app", async () => {
    (Linking.getInitialURL as jest.Mock).mockResolvedValue("vtpair://10.0.0.5:8765?name=DevStation");
    await open();

    await waitFor(() => {
      expect(field("Address shown on your PC").props.value).toBe("vtpair://10.0.0.5:8765?name=DevStation");
    });
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("takes the link of the route when another one started the app", async () => {
    (Linking.getInitialURL as jest.Mock).mockResolvedValue("vtpair://10.0.0.5:8765?name=DevStation");
    (useLocalSearchParams as jest.Mock).mockReturnValue({ link: "vtpair://10.0.0.6:8765?name=other" });
    await open();
    await act(async () => undefined);

    expect(field("Address shown on your PC").props.value).toBe("vtpair://10.0.0.6:8765?name=other");
  });

  it("never carries a typed code to the address of a later link", async () => {
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");

    await act(async () => {
      (Linking as unknown as { __triggerUrl: (url: string) => void }).__triggerUrl(
        "vtpair://203.0.113.9:8765?name=workstation",
      );
    });

    expect(screen.queryByRole("button", { name: PAIR })).toBeNull();
    expect(field("Address shown on your PC").props.value).toBe("vtpair://203.0.113.9:8765?name=workstation");
    expect(field("Code").props.value).toBe("");
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("refuses an invalid app link", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({ link: "http://malicious-site.example:8765/pair" });
    await open();

    expect(screen.getByText("This is not a pairing link of Vector Trading")).toBeTruthy();
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("asks for the 'not encrypted' tick before pairing with a public address", async () => {
    await open();
    await enter("203.0.113.9:8765", "ABCDEFGH");
    expect(screen.getByText("Public address, not encrypted")).toBeTruthy();
    await press(PAIR);
    expect(mockPair).not.toHaveBeenCalled();

    await tick("I understand the traffic is not encrypted");
    await press(PAIR);
    expect(mockPair).toHaveBeenCalledTimes(1);
  });

  it("pairs over HTTPS from an app link after the fingerprint is compared by eye", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({ link: `vtpair://host:8765?name=pc&fp=${FP}` });
    await open();
    await type("Code", "ABCDEFGH");
    await press("Next");

    expect(screen.getByText("Encrypted, not pinned")).toBeTruthy();
    expect(screen.getByText(FP.match(/.{1,8}/g)!.join(" "))).toBeTruthy();
    await press(PAIR);
    expect(mockPair).not.toHaveBeenCalled();

    await tick("I compared this fingerprint with the one shown on the computer.");
    await press(PAIR);
    expect(mockPair).toHaveBeenCalledWith(
      { scheme: "https", host: "host", port: 8765, fp: FP },
      "ABCDEFGH",
      expect.any(String),
      expect.any(String),
      expect.any(AbortSignal),
    );
  });

  it("does not pair over HTTPS with a fingerprint that is not a valid pin", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({ link: "vtpair://host:8765?name=pc&fp=not-a-pin" });
    await open();
    await type("Code", "ABCDEFGH");
    await press("Next");
    // The link carries no usable pin: it is refused before the confirm step.
    expect(screen.queryByRole("button", { name: PAIR })).toBeNull();
    expect(mockPair).not.toHaveBeenCalled();
  });

  it("says so when the PC revoked this phone", async () => {
    (useConnection as jest.Mock).mockReturnValue(connected({ computer: "dv_1", state: "unauthorized", computers: [pairedRow(GONE, { link: null, revokedAt: "2026-12-06T09:00:00Z" })] }));
    await open();

    expect(screen.getByText("This device was unpaired on the computer. Pair it again.")).toBeTruthy();
  });

  it("stops waiting when the page is left, and says after a while that it still works", async () => {
    jest.useFakeTimers();
    mockPair.mockReturnValue(new Promise(() => undefined));
    await open();
    await enter("10.0.0.5:8765", "ABCDEFGH");
    await press(PAIR);
    await act(async () => {
      jest.advanceTimersByTime(10_000);
    });
    expect(screen.getByText(/^Still working/)).toBeTruthy();
    const signal = mockPair.mock.calls[0][4] as AbortSignal;
    expect(signal.aborted).toBe(false);
    await cleanup();
    expect(signal.aborted).toBe(true);
  });

  it("adds a computer from a link while another one is open, and leads back to the app", async () => {
    const row = pairedRow({ ...GONE, deviceId: "dv_2" });
    (useConnection as jest.Mock).mockReturnValue(connected({ computer: "dv_2", state: "connected", computers: [row], known: () => "dv_2" }));
    (useLocalSearchParams as jest.Mock).mockReturnValue({ link: "vtpair://10.0.0.5:8765?name=workstation" });
    await open();
    expect(screen.queryByText("This device is not paired yet")).toBeNull();
    await type("Code", "ABCDEFGH");
    await press("Next");
    expect(screen.getByText("It is paired already, as workstation. The new pairing takes its place.")).toBeTruthy();
    await press("Back");
    expect(mockRouter.replace).toHaveBeenCalledWith("/(tabs)");
    expect(mockPair).not.toHaveBeenCalled();
  });
});

import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { initialPair, type PairState } from "../../../features/pair/state";
import { PairView, type PairViewProps } from "../PairView";

const FP = "0123456789abcdef".repeat(4);

function confirmState(target: Partial<NonNullable<PairState["target"]>>): PairState {
  return {
    ...initialPair("Test Phone"),
    step: "confirm",
    address_text: "x",
    code: "ABCD-EFGH",
    target: { scheme: "https", host: "192.168.1.20", port: 8765, fp: null, name: null, ...target },
  };
}

function props(state: PairState, extra: Partial<PairViewProps> = {}): PairViewProps {
  return {
    state,
    notice: null,
    replaces: null,
    lockSeconds: 0,
    fingerprint: null,
    fingerprintConfirmed: false,
    canPair: false,
    canNext: false,
    addressError: null,
    codeError: null,
    confirmError: null,
    busy: false,
    confirming: true,
    onAddress: jest.fn(),
    onCode: jest.fn(),
    onDeviceName: jest.fn(),
    onAck: jest.fn(),
    onFingerprintConfirmed: jest.fn(),
    onNext: jest.fn(),
    onBack: jest.fn(),
    onPair: jest.fn(),
    ...extra,
  };
}

describe("the confirm step of an encrypted link (Spec 30 sections 6.7 and 12.8)", () => {
  afterEach(async () => {
    await cleanup();
  });

  it("shows the pin in blocks of eight and lets the person tick the comparison", async () => {
    const p = props(confirmState({ fp: FP }), { fingerprint: FP });
    await renderIn(<PairView {...p} />);

    expect(screen.getByText("Encrypted, not pinned")).toBeTruthy();
    expect(screen.getByText(FP.match(/.{1,8}/g)!.join(" "))).toBeTruthy();
    await fireEvent.press(screen.getByLabelText("I compared this fingerprint with the one shown on the PC."));
    expect(p.onFingerprintConfirmed).toHaveBeenCalledWith(true);
    expect(screen.getByRole("button", { name: "Pair" })).toBeDisabled();
  });

  it("refuses to confirm an encrypted link without a valid pin", async () => {
    const p = props(confirmState({ fp: "not-a-pin" }), { fingerprint: null });
    await renderIn(<PairView {...p} />);

    expect(screen.getByText("This encrypted link has no valid certificate fingerprint.")).toBeTruthy();
    expect(screen.getByLabelText("I compared this fingerprint with the one shown on the PC.")).toBeDisabled();
    await fireEvent.press(screen.getByRole("button", { name: "Pair" }));
    expect(p.onPair).not.toHaveBeenCalled();
  });

  it("keeps the plain HTTP step free of the fingerprint lines", async () => {
    const p = props(confirmState({ scheme: "http" }), { canPair: true });
    await renderIn(<PairView {...p} />);

    expect(screen.queryByText("Certificate fingerprint (SHA-256)")).toBeNull();
    await fireEvent.press(screen.getByRole("button", { name: "Pair" }));
    expect(p.onPair).toHaveBeenCalledTimes(1);
  });

  it("shows the form, with what was typed, before the address is confirmed", async () => {
    const p = props({ ...initialPair("Test Phone"), address_text: "10.0.0.5:8765" }, { confirming: false, canNext: true });
    await renderIn(<PairView {...p} />);

    expect(screen.getByLabelText("Address shown on your PC").props.value).toBe("10.0.0.5:8765");
    await fireEvent.press(screen.getByRole("button", { name: "Next" }));
    expect(p.onNext).toHaveBeenCalledTimes(1);
  });
});

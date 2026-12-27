import { Keyboard, Platform, View, type KeyboardEvent } from "react-native";
import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { noop, renderIn } from "../../../design/primitives/__tests__/harness";
import type { PairAction } from "../../../features/pair/state";
import { inEveryWay } from "../../shared/__tests__/states";
import { PairView, type PairViewProps } from "../PairView";
import { ADDRESS, DEVICE, checked, failed, pairingIn, sent, typed } from "./states";

// Pair with a PC (Spec 30 section 12.8) in each of its states.

const FP = "0123456789abcdef".repeat(4);
const link = (fp: string) => `vtpair://100.101.102.103:8765?name=workstation&fp=${fp}`;

const draw = (actions: PairAction[], more: Partial<PairViewProps> = {}) => (
  <PairView {...pairingIn(...actions)} reason={null} known={null} onChange={noop} onPair={noop} onHome={noop} {...more} />
);
const DATA = [ADDRESS, DEVICE, "ABCD-EFGH", "workstation"];
const words = (locale: "en" | "vi", en: string, vi: string) => (locale === "vi" ? vi : en);
const button = (locale: "en" | "vi", en: string, vi: string) => screen.getByRole("button", { name: words(locale, en, vi) });

afterEach(async () => {
  await cleanup();
});

describe("pair", () => {
  it("pair empty", async () => {
    await inEveryWay(draw([]), ({ locale }) => {
      expect(screen.getByText(words(locale, "This device is not paired yet", "Thiết bị này chưa ghép nối"))).toBeTruthy();
      expect(screen.getByLabelText(words(locale, "Address shown on your PC", "Địa chỉ hiện trên PC")).props.value).toBe("");
      expect(button(locale, "Next", "Tiếp")).toBeDisabled();
      expect(screen.queryByText(/vth|Scan|Quét/)).toBeNull();
    }, { data: DATA });
  });

  it("pair ready", async () => {
    await inEveryWay(draw(checked()), ({ locale }) => {
      expect(screen.getByText(ADDRESS)).toBeTruthy();
      expect(screen.getByText("VPN")).toBeTruthy();
      expect(screen.getByText(words(locale, "Nothing has been sent yet. Pair sends the code to this address only.", "Chưa gửi gì. Bấm Ghép nối chỉ gửi mã đến địa chỉ này."))).toBeTruthy();
      expect(button(locale, "Pair", "Ghép nối")).toBeEnabled();
    }, { data: DATA });
  });

  it("pair loading", async () => {
    await inEveryWay(draw(sent), ({ locale }) => {
      expect(button(locale, "Pair", "Ghép nối").props.accessibilityState).toMatchObject({ busy: true });
      expect(button(locale, "Change the address or the code", "Đổi địa chỉ hoặc mã")).toBeDisabled();
    }, { data: DATA });
  });

  it("pair slow", async () => {
    await inEveryWay(draw([...sent, { type: "slow" }]), ({ locale }) => {
      expect(screen.getByText(words(locale, "Still working... The PC has not answered yet. Pair was sent once; do not press it again.", "Vẫn đang xử lý... PC chưa trả lời. Yêu cầu ghép đã gửi một lần, đừng bấm lại."))).toBeTruthy();
    }, { data: DATA });
  });

  it.each([
    ["wrong", 4, "This code is wrong. Check it on the computer and type it again. 4 tries left.", "Mã này sai. Xem lại mã trên máy tính và nhập lại. Còn 4 lần thử."],
    ["wrong", 1, "This code is wrong. Check it on the computer and type it again. 1 try left.", "Mã này sai. Xem lại mã trên máy tính và nhập lại. Còn 1 lần thử."],
    ["used", 3, "This code was used already. Make a new one on the computer.", "Mã này đã được dùng. Tạo mã mới trên máy tính."],
    ["expired", 3, "This code has expired. Make a new one on the computer.", "Mã này đã hết hạn. Tạo mã mới trên máy tính."],
    [null, null, "The code is wrong, used or expired. Make a new one on the computer.", "Mã sai, đã dùng hoặc đã hết hạn. Tạo mã mới trên máy tính."],
  ] as const)("pair error (a code that is %s, %s left)", async (answer, triesLeft, en, vi) => {
    await inEveryWay(draw(failed({ kind: "CODE", answer, triesLeft })), ({ locale }) => {
      expect(screen.getByText(words(locale, en, vi))).toBeTruthy();
      expect(screen.getByLabelText(words(locale, "Code", "Mã")).props.value).toBe("");
      expect(screen.getByLabelText(words(locale, "Address shown on your PC", "Địa chỉ hiện trên PC")).props.value).toBe(ADDRESS);
    }, { data: DATA });
  });

  it("pair large", async () => {
    const name = "the-computer-with-a-very-long-name-in-the-office-on-the-third-floor";
    const long = `vtpair://[fd7a:115c:a1e0:ab12:4843:cd96:6265:6667]:8765?name=${name.slice(0, 64)}`;
    await inEveryWay(draw(checked(long), { known: name }), ({ locale }) => {
      expect(screen.getByText("[fd7a:115c:a1e0:ab12:4843:cd96:6265:6667]:8765")).toBeTruthy();
      expect(screen.getByText(words(locale, `It is paired already, as ${name}. The new pairing takes its place.`, `Máy đã ghép nối với tên ${name}. Lần ghép nối mới sẽ thay thế.`))).toBeTruthy();
    }, { data: [...DATA, name, name.slice(0, 64), "[fd7a:115c:a1e0:ab12:4843:cd96:6265:6667]:8765"] });
  });

  it("pair realtime", async () => {
    // The lock counts down while the page is open.
    const locked: PairAction[] = [...sent, { type: "locked", seconds: 42 }];
    await inEveryWay(draw(locked), ({ locale }) => {
      expect(screen.getByText(words(locale, "Try again in 42 s.", "Thử lại sau 42 giây."))).toBeTruthy();
      expect(button(locale, "Pair", "Ghép nối")).toBeDisabled();
    }, { data: DATA });
    await renderIn(draw([...locked, { type: "tick" }]));
    expect(screen.getByText("Try again in 41 s.")).toBeTruthy();
  });

  it("pair paired", async () => {
    const onHome = jest.fn();
    await inEveryWay(draw([...sent, { type: "paired", id: "c_1", name: "workstation" }], { onHome }), async ({ locale }) => {
      expect(screen.getByText(words(locale, "Paired with workstation", "Đã ghép với workstation"))).toBeTruthy();
      expect(screen.getByText(new RegExp(DEVICE))).toBeTruthy();
      await fireEvent.press(button(locale, "Open the Feed", "Mở Bảng tin"));
    }, { data: DATA });
    expect(onHome).toHaveBeenCalledTimes(4);
  });

  it("pair error-network", async () => {
    await inEveryWay(draw(failed({ kind: "UNREACHABLE" })), ({ locale }) => {
      expect(screen.getByText(words(locale, `Cannot reach ${ADDRESS}.`, `Không kết nối được ${ADDRESS}.`))).toBeTruthy();
      expect(button(locale, "Pair", "Ghép nối")).toBeEnabled();
      expect(screen.queryByText(/vth/)).toBeNull();
    }, { data: DATA });
  });

  it("pair error-address", async () => {
    await inEveryWay(draw([...typed("workstation"), { type: "next" }]), ({ locale }) => {
      expect(screen.getByText(words(locale, "This is not the address the computer shows", "Đây không phải địa chỉ máy tính hiện"))).toBeTruthy();
    }, { data: DATA });
  });
});

// The state of the shell when no computer can be used: Pair is the only screen, and says why.
it("app-shell unpaired-notice", async () => {
  await inEveryWay(draw([], { reason: "This device was unpaired on the computer. Pair it again." }), ({ locale }) => {
    expect(screen.getByText(words(locale, "This device was unpaired on the computer. Pair it again.", "Thiết bị này đã bị hủy ghép nối trên máy tính. Hãy ghép nối lại."))).toBeTruthy();
    expect(screen.getByLabelText(words(locale, "Address shown on your PC", "Địa chỉ hiện trên PC"))).toBeTruthy();
    expect(screen.queryByRole("button", { name: words(locale, "Back", "Quay lại") })).toBeNull();
  }, { data: DATA });
});

describe("the check of an encrypted link (Spec 30 sections 6.7 and 12.8)", () => {
  const encrypted = (fp: string, ...more: PairAction[]): PairAction[] => [{ type: "link", url: link(fp) }, { type: "code", text: "ABCDEFGH" }, { type: "next" }, ...more];

  it("shows the pin in blocks of eight and lets the person tick the comparison", async () => {
    const onChange = jest.fn();
    await inEveryWay(draw(encrypted(FP), { onChange }), async ({ locale }) => {
      // This build has no pinning module, so it does not say that the certificate is pinned.
      expect(screen.getByText(words(locale, "Encrypted, not pinned", "Đã mã hóa, chưa kiểm tra chứng chỉ"))).toBeTruthy();
      expect(screen.getByText(FP.match(/.{1,8}/g)!.join(" "))).toBeTruthy();
      await fireEvent.press(screen.getByLabelText(words(locale, "I compared this fingerprint with the one shown on the computer.", "Tôi đã so dấu vân tay này với dấu hiện trên máy tính.")));
    }, { data: [...DATA, FP.match(/.{1,8}/g)!.join(" ")] });
    expect(onChange).toHaveBeenCalledWith({ type: "fp-confirm", checked: true });
  });

  it("keeps a plain address free of the fingerprint, and asks for the tick of a public one", async () => {
    await renderIn(draw(checked()));
    expect(screen.queryByText("Certificate fingerprint (SHA-256)")).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    await cleanup();
    await renderIn(draw(checked("203.0.113.40:8765")));
    expect(screen.getByText("Public address, not encrypted")).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: /I understand the traffic is not encrypted/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Pair" })).toBeDisabled();
  });

  it("says that a computer with another certificate got nothing", async () => {
    await inEveryWay(draw(failed({ kind: "CERTIFICATE" })), ({ locale }) => {
      expect(screen.getByText(words(locale, "This is not the computer of the link", "Đây không phải máy tính của link"))).toBeTruthy();
    }, { data: DATA });
  });
});

// The page is as high as the phone, so an iPhone's keyboard lies over its lower part: Next was under it. The page gives up what
// the keyboard covers, and its button can be scrolled above it.
describe("the keyboard over the page Pair", () => {
  const platform = Platform.OS;
  afterEach(() => {
    Platform.OS = platform;
    jest.restoreAllMocks();
  });

  it.each([
    ["ios", "keyboardWillChangeFrame", "keyboardWillHide"],
    ["android", "keyboardDidShow", "keyboardDidHide"],
  ] as const)("covers neither a field nor Next on %s", async (os, show, hide) => {
    Platform.OS = os;
    const listeners = new Map<string, (event: KeyboardEvent) => void>();
    jest.spyOn(Keyboard, "addListener").mockImplementation((name, listener) => {
      listeners.set(name, listener as (event: KeyboardEvent) => void);
      return { remove: () => undefined } as never;
    });
    jest.spyOn(View.prototype as never, "measureInWindow").mockImplementation(((done: (x: number, y: number, width: number, height: number) => void) => done(0, 0, 402, 874)) as never);
    const emit = (name: string, screenY: number) =>
      act(async () => listeners.get(name)?.({ endCoordinates: { screenX: 0, screenY, width: 5000, height: 874 - screenY } } as KeyboardEvent));
    await renderIn(draw(typed()));

    await emit(show, 545);
    const page = screen.getByTestId("keyboard-room");
    expect(page).toHaveStyle({ paddingBottom: 874 - 545 });
    expect(within(page).getByRole("button", { name: "Next" })).toBeEnabled();
    expect(within(page).getByLabelText("Name of this phone")).toBeTruthy();

    await emit(hide, 874);
    expect(page).toHaveStyle({ paddingBottom: 0 });
  });
});

import type { ReactNode } from "react";
import { cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { errorState, emptyState, fullState, loadingState } from "../../shared/state";
import type { ScreenState } from "../../../design/contract/common";
import type { Computer } from "../../../design/contract/computers";
import { noop, renderIn, wrap } from "../../../design/primitives/__tests__/harness";
import type { PairAction } from "../../../features/pair/state";
import { BesideList, useBeside } from "../../shared/BesideList";
import { COMPUTERS, Frame, LANDSCAPE, LAPTOP, NOW_ISO, OFFICE, WORKSTATION, ago, inEveryWay, textOf } from "../../shared/__tests__/states";
import { ADDRESS, DEVICE, checked, failed, pairingIn, sent, typed } from "../../pair/__tests__/states";
import { ComputerGone, ComputerPage, type ComputerAsk, type ComputerPageProps } from "../ComputerPage";
import { ComputersList, type ComputersListProps } from "../ComputersList";
import { PairSheetView, type PairSheetViewProps } from "../PairSheetView";

// The paired computers in each of their states: the list, the page of one, its questions, and the pair sheet over them.

type Locale = "en" | "vi";
const words = (locale: Locale, en: string, vi: string) => (locale === "vi" ? vi : en);
const button = (locale: Locale, en: string, vi: string) => screen.getByRole("button", { name: words(locale, en, vi) });
const full = (rows: readonly Computer[]) => fullState([...rows], NOW_ISO);
const AWAY: Computer = { ...OFFICE, last_seen: ago(3 * 60) };
const REVOKED: Computer = { ...OFFICE, state: "revoked", revoked_at: "2026-12-04T10:00:00Z" };
const LONG = "the-computer-with-a-very-long-name-in-the-office-on-the-third-floor";

interface Draw extends Partial<Omit<ComputersListProps, "state" | "current">>, Partial<Omit<ComputerPageProps, "ask" | "computer" | "current" | "onBack">> {
  state?: ScreenState<Computer[]>;
  /** The computer whose page is open; without it the list is the page. */
  id?: string;
  on?: string;
  ask?: ComputerAsk;
  over?: ReactNode;
}

function Picture({ state = full([WORKSTATION, LAPTOP, AWAY]), id, on, opening = null, ask, over, ...ports }: Draw) {
  const beside = useBeside();
  const rows = state.data ?? [];
  const current = on ?? rows[0]?.id ?? null;
  const open = rows.find((row) => row.id === (id ?? (beside ? current : null)));
  return (
    <>
      <BesideList
        list={<ComputersList state={state} onOpen={noop} onPair={noop} onRetry={noop} onBack={noop} {...ports} current={current} opening={opening} open={open?.id ?? null} />}
        detail={
          open ? (
            <ComputerPage onUse={noop} onPair={noop} onRename={noop} onName={noop} onSave={noop} onForget={noop} onForgetYes={noop} onClose={noop} onBack={noop} {...ports} computer={open} current={open.id === current} trying={open.id === opening} last={rows.length === 1} ask={ask ?? null} />
          ) : undefined
        }
        hint={{ icon: "laptop", title: "Computers", text: "The computer you choose opens here." }}
      />
      {over}
    </>
  );
}

const at = (draw: Draw = {}) => (
  <Frame address={draw.id ? `/computers/${draw.id}` : "/computers"} computers={draw.state ?? full(COMPUTERS)} current={draw.on}>
    <Picture {...draw} />
  </Frame>
);

/** The page of one computer: beside the list on a landscape tablet, in its place on a phone. */
const pageShows = (text: string | RegExp) => expect(screen.getAllByText(text).length).toBeGreaterThan(0);

afterEach(async () => {
  await cleanup();
});

describe("computers", () => {
  it("computers ready", async () => {
    await inEveryWay(at({ state: full([WORKSTATION, LAPTOP, AWAY]) }), ({ locale }) => {
      const list = within(screen.getByLabelText(words(locale, "Paired computers", "Máy tính đã ghép nối")));
      expect(textOf(list.getByRole("button", { name: /workstation/ }))).toMatch(words(locale, "The app is on it", "Ứng dụng đang dùng máy này"));
      expect(textOf(list.getByRole("button", { name: /office-server/ }))).toMatch(words(locale, "Last answered 3 h ago", "Trả lời lần cuối 3 giờ trước"));
      // A computer that answers has nothing more to say: no empty line under it.
      expect(list.getByRole("button", { name: /laptop/ }).queryAll((part) => part.type === "Text" && textOf(part) === "")).toEqual([]);
      expect(button(locale, "Pair a computer", "Ghép nối máy tính")).toBeTruthy();
      expect(screen.queryByText(/Main computer|Máy chính|Later|Sau này/)).toBeNull();
    });
  });

  it.each([
    ["loading", false],
    ["slow", true],
  ])("computers %s", async (_name, slow) => {
    await inEveryWay(at({ state: loadingState<Computer[]>(slow) }), ({ locale }) => {
      expect(screen.getByLabelText(words(locale, "Loading the paired computers", "Đang tải danh sách máy tính"))).toBeTruthy();
      expect(screen.queryByText(words(locale, "Still working...", "Vẫn đang xử lý...")) !== null).toBe(slow);
      expect(screen.queryByRole("button", { name: words(locale, "Pair a computer", "Ghép nối máy tính") })).toBeNull();
    });
  });

  it("computers empty", async () => {
    await inEveryWay(at({ state: emptyState<Computer[]>([], NOW_ISO) }), ({ locale }) => {
      pageShows(words(locale, "No computer is paired", "Chưa ghép nối máy tính nào"));
      expect(button(locale, "Pair a computer", "Ghép nối máy tính")).toBeTruthy();
    });
  });

  it("computers error", async () => {
    const onRetry = jest.fn();
    const state = errorState<Computer[]>({ code: "STORAGE", message: "The list of paired computers could not be read.", problems: [], retryable: true, command: null });
    await inEveryWay(at({ state, onRetry }), async ({ locale }) => {
      pageShows(words(locale, "The computers did not load", "Không tải được danh sách máy tính"));
      await fireEvent.press(button(locale, "Try again", "Thử lại"));
    }, { data: state });
    expect(onRetry).toHaveBeenCalledTimes(4);
  });

  it("computers large", async () => {
    const rows = Array.from({ length: 16 }, (_, n): Computer => ({ ...LAPTOP, id: `c_${n}`, name: n === 7 ? LONG : `computer-${n}` }));
    const onOpen = jest.fn();
    await inEveryWay(at({ state: full(rows), onOpen }), async () => {
      const last = screen.getByRole("button", { name: /computer-15/ });
      await fireEvent.press(last);
    }, { data: rows });
    expect(onOpen).toHaveBeenCalledWith("c_15");
  });

  it("computers realtime", async () => {
    await renderIn(at({ state: full([WORKSTATION, AWAY]) }));
    expect(textOf(screen.getByRole("button", { name: /office-server/ }))).toMatch(/Not reachable/);
    const back: Computer = { ...OFFICE, state: "connected", working: 1, waiting: 0 };
    await screen.rerender(wrap(at({ state: full([WORKSTATION, back]) })));
    expect(textOf(screen.getByRole("button", { name: /office-server/ }))).toMatch(/Connected.*1 working/);
    await cleanup();
    await inEveryWay(at({ state: full([WORKSTATION, back]) }), ({ locale }) => {
      expect(textOf(screen.getByRole("button", { name: /office-server/ }))).toMatch(words(locale, "1 working", "1 đang chạy"));
    });
  });

  it("computers computer", async () => {
    await inEveryWay(at({ id: "c_workstation", state: full([{ ...WORKSTATION, encryption: "Encrypted by your VPN" }, LAPTOP]) }), ({ locale }) => {
      pageShows(words(locale, "The app is on this computer: every place shows its data.", "Ứng dụng đang dùng máy tính này: mọi trang hiện dữ liệu của nó."));
      pageShows(words(locale, "Through your private VPN, from anywhere it is on.", "Qua VPN riêng của bạn, ở bất cứ đâu có VPN."));
      pageShows(words(locale, "Encrypted by your VPN", "Được VPN của bạn mã hóa"));
      pageShows("100.101.102.103:8765");
      pageShows("vth 0.3.0");
      expect(screen.queryByRole("button", { name: words(locale, "Use this computer", "Dùng máy tính này") })).toBeNull();
    });
  });

  it("computers computer-other", async () => {
    const onUse = jest.fn();
    await inEveryWay(at({ id: "c_laptop", onUse }), async ({ locale }) => {
      await fireEvent.press(button(locale, "Use this computer", "Dùng máy tính này"));
    });
    expect(onUse).toHaveBeenCalledTimes(4);
  });

  it("computers computer-long-name", async () => {
    await inEveryWay(at({ id: "c_long", state: full([WORKSTATION, { ...LAPTOP, id: "c_long", name: LONG }]) }), () => {
      expect(screen.getByRole("header", { name: LONG })).toBeTruthy();
    }, { data: LONG });
  });

  it("computers computer-trying", async () => {
    await inEveryWay(at({ id: "c_laptop", opening: "c_laptop" }), ({ locale }) => {
      pageShows(words(locale, "Connecting", "Đang kết nối"));
      expect(button(locale, "Use this computer", "Dùng máy tính này").props.accessibilityState).toMatchObject({ busy: true });
    });
  });

  it("computers computer-reconnecting", async () => {
    await inEveryWay(at({ id: "c_laptop", state: full([WORKSTATION, { ...LAPTOP, state: "reconnecting" }]) }), ({ locale }) => {
      pageShows(words(locale, "The connection was lost", "Đã mất kết nối"));
      pageShows(words(locale, "Reconnecting", "Đang kết nối lại"));
    });
  });

  it("computers computer-unreachable", async () => {
    const onUse = jest.fn();
    await inEveryWay(at({ id: "c_office", on: "c_office", state: full([WORKSTATION, AWAY]), onUse }), async ({ locale }) => {
      pageShows(words(locale, "It does not answer", "Máy không trả lời"));
      await fireEvent.press(button(locale, "Try again", "Thử lại"));
    });
    expect(onUse).toHaveBeenCalledTimes(4);
  });

  it("computers computer-revoked", async () => {
    const onPair = jest.fn();
    await inEveryWay(at({ id: "c_office", state: full([WORKSTATION, REVOKED]), onPair }), async ({ locale }) => {
      pageShows(words(locale, "It does not accept this device any more", "Máy không còn chấp nhận thiết bị này"));
      pageShows(words(locale, "This device was unpaired there on 2026-12-04. Pair it again to use it.", "Thiết bị này đã bị hủy ghép nối trên máy đó ngày 2026-12-04. Ghép nối lại để dùng."));
      expect(screen.queryByRole("button", { name: words(locale, "Use this computer", "Dùng máy tính này") })).toBeNull();
      await fireEvent.press(button(locale, "Pair it again", "Ghép nối lại"));
    });
    expect(onPair).toHaveBeenCalledTimes(4);
    // The list says since when, and a key this device lost says so.
    await renderIn(at({ state: full([WORKSTATION, REVOKED]) }));
    expect(textOf(screen.getByRole("button", { name: /office-server/ }))).toMatch(/Unpaired there.*Unpaired on 2026-12-04/);
    await cleanup();
    await inEveryWay(at({ id: "c_office", state: full([WORKSTATION, { ...REVOKED, revoked_at: null }]) }), ({ locale }) => {
      pageShows(words(locale, "The key of the pairing is gone", "Khóa ghép nối không còn"));
    });
  });

  it("computers rename", async () => {
    const onSave = jest.fn();
    await inEveryWay(at({ id: "c_laptop", ask: { what: "rename", name: "travel laptop", busy: false, problem: null }, onSave }), async ({ locale }) => {
      expect(screen.getByLabelText(words(locale, "Name on this device", "Tên trên thiết bị này")).props.value).toBe("travel laptop");
      await fireEvent.press(button(locale, "Save", "Lưu"));
    });
    expect(onSave).toHaveBeenCalledTimes(4);
    await renderIn(at({ id: "c_laptop", ask: { what: "rename", name: " laptop ", busy: false, problem: null } }));
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("computers rename-failed", async () => {
    await inEveryWay(at({ id: "c_laptop", ask: { what: "rename", name: "travel laptop", busy: false, problem: "The name could not be kept on this device." } }), ({ locale }) => {
      pageShows(words(locale, "The name was not saved", "Chưa lưu được tên"));
      expect(button(locale, "Save", "Lưu")).toBeEnabled();
    });
  });

  it("computers forget-confirm", async () => {
    const onForgetYes = jest.fn();
    await inEveryWay(at({ id: "c_workstation", ask: { what: "forget", busy: false, problem: null }, onForgetYes }), async ({ locale }) => {
      pageShows(words(locale, "Forget workstation?", "Quên workstation?"));
      pageShows(words(locale, "Agents and schedules you made from here stay on that computer.", "Agent và lịch bạn tạo từ đây vẫn ở trên máy tính đó."));
      pageShows(words(locale, "The app is on it now and turns to another one.", "Ứng dụng đang dùng máy này và sẽ chuyển sang máy khác."));
      await fireEvent.press(button(locale, "Forget workstation", "Quên workstation"));
    });
    expect(onForgetYes).toHaveBeenCalledTimes(4);
  });

  it("computers forget-last", async () => {
    await inEveryWay(at({ id: "c_workstation", state: full([WORKSTATION]), ask: { what: "forget", busy: false, problem: null } }), ({ locale }) => {
      pageShows(words(locale, "After this the app has no computer to show.", "Sau đó ứng dụng không còn máy tính nào để hiện."));
    });
  });

  it("computers forgetting", async () => {
    await inEveryWay(at({ id: "c_laptop", ask: { what: "forget", busy: true, problem: null } }), ({ locale }) => {
      expect(button(locale, "Forget laptop", "Quên laptop").props.accessibilityState).toMatchObject({ busy: true });
      expect(button(locale, "Cancel", "Hủy")).toBeDisabled();
    });
  });

  it("computers forget-failed", async () => {
    await inEveryWay(at({ id: "c_laptop", ask: { what: "forget", busy: false, problem: "The pairing could not be removed from this device." } }), ({ locale }) => {
      pageShows(words(locale, "It was not forgotten", "Chưa quên được máy tính"));
      expect(button(locale, "Forget laptop", "Quên laptop")).toBeEnabled();
    });
  });

  it("says that an address names no paired computer", async () => {
    await inEveryWay(
      <Frame address="/computers/c_gone">
        <ComputerGone onBack={noop} />
      </Frame>,
      ({ locale }) => pageShows(words(locale, "This computer is not paired", "Máy tính này chưa ghép nối")),
    );
  });
});

describe("the pair sheet", () => {
  const DATA = [ADDRESS, DEVICE, "ABCD-EFGH", "travel-laptop"];
  const sheet = (actions: PairAction[], more: Partial<PairSheetViewProps> = {}) =>
    at({ over: <PairSheetView {...pairingIn(...actions)} known={null} onChange={noop} onPair={noop} onCancel={noop} onUse={noop} onClose={noop} {...more} /> });
  const inside = () => within(screen.getByTestId("bottom-sheet"));
  const press = (locale: Locale, en: string, vi: string) => fireEvent.press(inside().getByRole("button", { name: words(locale, en, vi) }));

  // There is no camera and no picture code (Spec 30 section 12.1): what the design draws for the camera is the typed form.
  it.each(["pair-scan", "pair-camera-off", "pair-camera-failed"])("computers %s: no camera, the sheet opens at the typed form", async () => {
    await inEveryWay(sheet([]), ({ locale }) => {
      expect(inside().getByLabelText(words(locale, "Address", "Địa chỉ")).props.value).toBe("");
      expect(inside().getByRole("button", { name: words(locale, "Next", "Tiếp") })).toBeDisabled();
      expect(inside().queryByText(/scan|camera|quét|máy ảnh/i)).toBeNull();
    }, { data: DATA });
  });

  it("computers pair-type", async () => {
    const onChange = jest.fn();
    await inEveryWay(sheet(typed(), { onChange }), async ({ locale }) => {
      expect(inside().getByLabelText(words(locale, "Code", "Mã")).props.value).toBe("ABCD-EFGH");
      await press(locale, "Next", "Tiếp");
    }, { data: DATA });
    expect(onChange).toHaveBeenLastCalledWith({ type: "next" });
  });

  it("computers pair-check", async () => {
    const onPair = jest.fn();
    await inEveryWay(sheet(checked(), { onPair }), async ({ locale }) => {
      expect(inside().getByText(ADDRESS)).toBeTruthy();
      expect(inside().getByText(words(locale, "Is this the address the computer shows? Nothing has been sent yet.", "Đây có phải địa chỉ máy tính hiện không? Chưa có gì được gửi."))).toBeTruthy();
      expect(onPair.mock.calls.length).toBeLessThan(4);
      await press(locale, "Pair", "Ghép nối");
    }, { data: DATA });
    expect(onPair).toHaveBeenCalledTimes(4);
  });

  it("computers pair-check-public", async () => {
    await inEveryWay(sheet(checked("203.0.113.40:8765"), { known: "laptop" }), ({ locale }) => {
      expect(inside().getByText(words(locale, "Public address, not encrypted", "Địa chỉ công khai, không mã hóa"))).toBeTruthy();
      expect(inside().getByText(words(locale, "It is paired already, as laptop. The new pairing takes its place.", "Máy đã ghép nối với tên laptop. Lần ghép nối mới sẽ thay thế."))).toBeTruthy();
      expect(inside().getByRole("checkbox")).toBeTruthy();
      expect(inside().getByRole("button", { name: words(locale, "Pair", "Ghép nối") })).toBeDisabled();
    }, { data: DATA });
  });

  it("computers pair-waiting", async () => {
    const onCancel = jest.fn();
    await inEveryWay(sheet(sent, { onCancel }), async ({ locale }) => {
      expect(inside().getByText(words(locale, `Waiting for ${ADDRESS}`, `Đang chờ ${ADDRESS}`))).toBeTruthy();
      expect(inside().queryByRole("button", { name: words(locale, "Pair", "Ghép nối") })).toBeNull();
      await press(locale, "Cancel", "Hủy");
    }, { data: DATA });
    expect(onCancel).toHaveBeenCalledTimes(4);
  });

  it("computers pair-slow", async () => {
    await inEveryWay(sheet([...sent, { type: "slow" }]), ({ locale }) => {
      expect(inside().getByText(words(locale, "Still working... The computer has not answered yet. The code was sent once.", "Vẫn đang xử lý... Máy tính chưa trả lời. Mã chỉ được gửi một lần."))).toBeTruthy();
    }, { data: DATA });
  });

  it("computers pair-wrong-code", async () => {
    await inEveryWay(sheet(failed({ kind: "CODE", answer: "wrong", triesLeft: 3 })), ({ locale }) => {
      expect(inside().getByText(words(locale, "This code is wrong. Check it on the computer and type it again. 3 tries left.", "Mã này sai. Xem lại mã trên máy tính và nhập lại. Còn 3 lần thử."))).toBeTruthy();
      expect(inside().getByLabelText(words(locale, "Code", "Mã")).props.value).toBe("");
    }, { data: DATA });
  });

  it("computers pair-expired", async () => {
    await inEveryWay(sheet(failed({ kind: "CODE", answer: "expired", triesLeft: 3 })), ({ locale }) => {
      expect(inside().getByText(words(locale, "The code has expired", "Mã đã hết hạn"))).toBeTruthy();
      expect(inside().queryByText(/minute|phút/)).toBeNull();
    }, { data: DATA });
  });

  it("computers pair-refused", async () => {
    await inEveryWay(sheet(failed({ kind: "REFUSED", message: "device_name must be 1 to 64 characters" })), ({ locale }) => {
      expect(inside().getByText(words(locale, "The computer did not accept the pairing", "Máy tính không chấp nhận ghép nối"))).toBeTruthy();
      expect(inside().getByText("device_name must be 1 to 64 characters")).toBeTruthy();
    }, { data: [...DATA, "device_name must be 1 to 64 characters"] });
  });

  it("computers pair-unreachable", async () => {
    await inEveryWay(sheet(failed({ kind: "UNREACHABLE" })), ({ locale }) => {
      expect(inside().getByText(words(locale, `Cannot reach ${ADDRESS}.`, `Không kết nối được ${ADDRESS}.`))).toBeTruthy();
      expect(inside().getByRole("button", { name: words(locale, "Pair", "Ghép nối") })).toBeEnabled();
    }, { data: DATA });
  });

  it("computers pair-done", async () => {
    const onUse = jest.fn();
    const onClose = jest.fn();
    await inEveryWay(sheet([...sent, { type: "paired", id: "c_new", name: "travel-laptop" }], { onUse, onClose }), async ({ locale }) => {
      expect(inside().getByText(words(locale, "Paired with travel-laptop", "Đã ghép với travel-laptop"))).toBeTruthy();
      await press(locale, "Use it now", "Dùng ngay");
      await press(locale, "Done", "Xong");
    }, { data: DATA });
    expect(onUse).toHaveBeenCalledTimes(4);
    expect(onClose).toHaveBeenCalledTimes(4);
  });

  it("keeps the page of the open computer beside the list on a landscape tablet", async () => {
    await inEveryWay(at({}), ({ locale }) => {
      expect(screen.getByRole("header", { name: "workstation" })).toBeTruthy();
      expect(screen.queryByRole("button", { name: words(locale, "Back to Computers", "Về Máy tính") })).toBeNull();
    }, { widths: [LANDSCAPE] });
  });
});

// On iOS a sheet is a window of its own. One that is taken away while it still slides in stays over the page, unseen, and no tap
// reaches the app any more. A computer answers within 100 ms, so the steps must not each open a window.
it("the pair sheet is one window from the form to the end", async () => {
  const draw = (actions: PairAction[]) => <PairSheetView {...pairingIn(...actions)} known={null} onChange={noop} onPair={noop} onCancel={noop} onUse={noop} onClose={noop} />;
  const view = await renderIn(draw(typed()));
  const sheet = screen.getByTestId("bottom-sheet");
  const steps: [PairAction[], string][] = [
    [checked(), "Check the address"],
    [sent, "Pairing"],
    [[...sent, { type: "paired", id: "d_lab", name: "lab" }], "Paired"],
    [failed({ kind: "CODE", answer: "expired", triesLeft: 3 }), "Pair a computer"],
  ];
  for (const [actions, title] of steps) {
    await view.rerender(wrap(draw(actions)));
    expect(screen.getByRole("header", { name: title })).toBeTruthy();
    expect(screen.getByTestId("bottom-sheet")).toBe(sheet);
  }
});

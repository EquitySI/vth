import { screen } from "@testing-library/react-native";
import { FILLS_PAGE } from "../screen";
import { PHONE, textOf } from "../../shared/__tests__/states";
import { HALTED, MAIN, NEEDS, SNAPSHOT, accountWays, button, errorState, failedAll, failure, fill, full, haltOf, loaded, noButton, nothingYet, waiting } from "../../trading-live/__tests__/pictures";

// One test for each state of an account in the design: over Live on a phone, beside it on a tablet on its side, in English
// and in Vietnamese.

const HALT = "Halt account binance:main";
const haltButton = (key: string) => button(new RegExp(`^(Halt account|Halt tài khoản) ${key}$`));
const noHalt = (key: string) => noButton(new RegExp(`^(Halt account|Halt tài khoản) ${key}$`));

describe("account-detail", () => {
  it("account-detail ready", async () => {
    await accountWays({}, ({ t, width }) => {
      expect(screen.getAllByText("binance:main")).toHaveLength(width === PHONE ? 1 : 2);
      expect(screen.getByText(t("Balances and positions", "Số dư và vị thế"))).toBeTruthy();
      expect(screen.getAllByText("529.32 USDT").length).toBeGreaterThan(0);
      expect(screen.getByText("ETHUSDT")).toBeTruthy();
      expect(haltButton("binance:main")).toBeTruthy();
    });
  });

  it("account-detail loading", async () => {
    await accountWays({ blocks: waiting() }, ({ t }) => {
      expect(screen.getByLabelText(t("Loading the account", "Đang tải tài khoản"))).toBeTruthy();
      // Halt stops new orders, so it never waits for the page.
      expect(haltButton("binance:main")).toBeTruthy();
    });
  });

  it("account-detail empty", async () => {
    await accountWays({ blocks: nothingYet() }, ({ t }) => {
      expect(screen.getByText(t("No open positions. The account holds cash only.", "Không có vị thế mở. Tài khoản chỉ giữ tiền mặt."))).toBeTruthy();
      expect(screen.getByText(t("No open orders. Nothing is waiting on the book.", "Không có lệnh đang mở. Không có gì đang chờ trên sổ lệnh."))).toBeTruthy();
      expect(screen.getByText(t("No fills yet. Orders that fill on the venue appear here.", "Chưa có khớp lệnh. Lệnh khớp trên sàn sẽ hiện ở đây."))).toBeTruthy();
    });
  });

  it("account-detail error", async () => {
    await accountWays({ blocks: failedAll() }, ({ t }) => {
      expect(screen.getByText(t("The account did not load", "Không tải được tài khoản"))).toBeTruthy();
      expect(haltButton("binance:main")).toBeTruthy();
    });
  });

  it("account-detail slow", async () => {
    await accountWays({ blocks: waiting(true) }, ({ t }) => expect(screen.getAllByText(t("Still working...", "Vẫn đang xử lý...")).length).toBeGreaterThan(0));
  });

  it("account-detail large", async () => {
    const fills = Array.from({ length: FILLS_PAGE }, (_, at) => fill(`F${at}`, 10 + at));
    await accountWays({ blocks: { ...loaded(), fills: full(fills) } }, ({ t }) => {
      expect(button(t("Show 25 more", "Xem thêm 25"))).toBeTruthy();
    });
  });

  it("counts the positions under Equity", async () => {
    const [one] = SNAPSHOT.positions;
    for (const [count, held] of [[1, "116.82"], [2, "233.64"]] as const) {
      const positions = Array.from({ length: count }, (_, at) => ({ ...one!, symbol: `S${at}`, market_value: "116.82" }));
      await accountWays({ blocks: { ...loaded(), snapshot: full({ ...SNAPSHOT, positions }) } }, ({ t }) => {
        expect(screen.getByText(t(`${held} in ${count} position${count === 1 ? "" : "s"}`, `${held} trong ${count} vị thế`))).toBeTruthy();
      });
    }
  });

  it("account-detail realtime", async () => {
    const came = fill("F9", 0);
    await accountWays({ blocks: { ...loaded(), fills: full([came, fill("F1", 60)]) }, fresh: [came] }, ({ t }) => {
      expect(screen.getByText(t("Buy order on BTCUSDT filled at 97,100.00", "Lệnh mua BTCUSDT đã khớp tại 97,100.00"))).toBeTruthy();
      expect(screen.getAllByText(t("New", "Mới"))).toHaveLength(1);
    });
  });

  it("account-detail needs-auth", async () => {
    await accountWays({ account: NEEDS, blocks: { ...waiting(), head: full(NEEDS), doctor: loaded().doctor } }, ({ t }) => {
      expect(screen.getAllByText(t("Sign in on the PC", "Đăng nhập trên PC")).length).toBeGreaterThan(0);
      expect(screen.queryByText(t("Drift", "Độ lệch"))).toBeNull();
      expect(haltButton(NEEDS.key)).toBeTruthy();
    });
  });

  it("account-detail block-failed", async () => {
    await accountWays({ blocks: { ...loaded(), fills: errorState(failure) } }, ({ t }) => {
      expect(screen.getByText(t("The fills did not load", "Không tải được khớp lệnh"))).toBeTruthy();
      expect(screen.getByText("ETHUSDT")).toBeTruthy();
    });
  });

  it("account-detail halt-confirm", async () => {
    await accountWays({ halt: haltOf({ phase: "asking", key: MAIN.key }) }, ({ t }) => {
      expect(screen.getByText(t("Halt binance:main?", "Halt binance:main?"))).toBeTruthy();
      expect(button(t("Cancel", "Hủy"))).toBeTruthy();
    });
  });

  it("account-detail halting", async () => {
    await accountWays({ halt: haltOf({ phase: "sending", key: MAIN.key }) }, ({ t }) => {
      expect(screen.getByText(t("Halting...", "Đang Halt..."))).toBeTruthy();
    });
  });

  it("account-detail halted", async () => {
    await accountWays({ account: HALTED, blocks: loaded(HALTED), halt: haltOf({}, HALTED.key) }, ({ t }) => {
      expect(screen.getByText(t("New orders on this account are refused until someone resumes it on the PC.", "Lệnh mới của tài khoản này bị từ chối cho đến khi có người cho tiếp tục trên PC."))).toBeTruthy();
      expect(noHalt(HALTED.key)).toBeNull();
    });
  });
});

it("marks the open account in the list beside it", async () => {
  await accountWays({}, ({ width }) => {
    if (width !== PHONE) {
      const open = screen.getAllByRole("button").filter((element) => element.props.accessibilityState?.selected && textOf(element).includes("binance:main"));
      expect(open).toHaveLength(1);
      expect(textOf(open[0]!)).not.toContain(HALT);
    }
  });
});

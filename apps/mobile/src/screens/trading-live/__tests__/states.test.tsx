import { screen, within } from "@testing-library/react-native";
import { PHONE, textOf } from "../../shared/__tests__/states";
import { ACCOUNTS, HALTED, MAIN, NOW_ISO, bookOf, button, emptyState, errorState, failure, full, haltOf, liveWays, loadingState, noButton } from "./pictures";

// One test for each state of Live in the design, on a phone and on a tablet on its side, in English and in Vietnamese.

const row = (key: string): string => textOf(button(new RegExp(`Open ${key}$|Mở ${key}$`)));

describe("trading-live", () => {
  it("trading-live ready", async () => {
    await liveWays({}, ({ t, width }) => {
      expect(screen.getByText(t("Updated 09:00:00 UTC", "Cập nhật lúc 09:00:00 UTC"))).toBeTruthy();
      expect(row("binance:main")).toContain("Live");
      expect(row("fake:main")).toContain("Sandbox");
      expect(row("okx:main")).toContain(t("Halted", "Đã Halt"));
      expect(button("Halt fake:main")).toBeTruthy();
      expect(noButton("Halt okx:main")).toBeNull();
      expect(screen.getByText(t("Sign in on the PC", "Đăng nhập trên PC"))).toBeTruthy();
      // The computer has no figure of today, and the rest of trading is the PC's.
      expect(screen.queryByText(/today|hôm nay|Orders, Positions and Logs/i)).toBeNull();
      expect(screen.queryByText(t("No account is open", "Chưa mở tài khoản nào")) !== null).toBe(width !== PHONE);
    });
  });

  it("trading-live loading", async () => {
    await liveWays({ state: loadingState() }, ({ t }) => expect(screen.getByLabelText(t("Loading live", "Đang tải Live"))).toBeTruthy());
  });

  it("trading-live empty", async () => {
    await liveWays({ state: emptyState([], NOW_ISO) }, ({ t }) => {
      expect(screen.getByText(t("No account yet", "Chưa có tài khoản"))).toBeTruthy();
      expect(screen.getByText(t("Connect a broker or an exchange on the PC. It shows here with its Halt.", "Kết nối một công ty chứng khoán hoặc sàn trên PC. Tài khoản sẽ hiện ở đây cùng nút Halt."))).toBeTruthy();
      expect(noButton(/Accounts|Halt/)).toBeNull();
    });
  });

  it("trading-live error", async () => {
    await liveWays({ state: errorState(failure) }, ({ t }) => {
      expect(screen.getByText(t("Live did not load", "Không tải được Live"))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeTruthy();
    });
  });

  it("trading-live slow", async () => {
    await liveWays({ state: loadingState(true) }, ({ t }) => expect(screen.getByText(t("Still working...", "Vẫn đang xử lý..."))).toBeTruthy());
  });

  it("trading-live large", async () => {
    const many = Array.from({ length: 24 }, (_, at) => bookOf({ ...MAIN, key: `broker${at}:main` }));
    await liveWays({ state: full(many) }, () => {
      expect(screen.getAllByRole("button", { name: /^Halt broker\d+:main$/ })).toHaveLength(24);
    });
  });

  it("trading-live realtime", async () => {
    // Another answer came: an order has filled, so it left the book and the position is there.
    await liveWays({ state: full([bookOf(MAIN, { open_orders: 0, positions: 3, equity: "541.10" })]) }, () => {
      expect(screen.getAllByText("541.10 USDT").length).toBeGreaterThan(0);
      expect(screen.getAllByText("3").length).toBeGreaterThan(0);
    });
  });

  it("trading-live stale", async () => {
    await liveWays({ state: errorState(failure, full(ACCOUNTS)) }, ({ t }) => {
      expect(screen.getByText(t("Could not refresh. These are old numbers.", "Không làm mới được. Đây là số liệu cũ."))).toBeTruthy();
      expect(button("Halt binance:main")).toBeTruthy();
    });
  });

  it("trading-live trading", async () => {
    await liveWays({ state: full([bookOf(MAIN)]) }, ({ t }) => {
      expect(row("binance:main")).toContain(t("Trading enabled", "Đã bật giao dịch"));
      expect(within(screen.getByLabelText(t("Totals of all accounts", "Tổng của mọi tài khoản"))).getByText("529.32 USDT")).toBeTruthy();
    });
  });

  it("trading-live halt-confirm", async () => {
    await liveWays({ halt: haltOf({ phase: "asking", key: "binance:main" }) }, ({ t }) => {
      expect(screen.getByText(t("Halt binance:main?", "Halt binance:main?"))).toBeTruthy();
      expect(button(t("Cancel", "Hủy"))).toBeTruthy();
    });
  });

  it("trading-live halting", async () => {
    await liveWays({ halt: haltOf({ phase: "sending", key: "binance:main" }) }, ({ t }) => {
      expect(screen.getByText(t("Halting...", "Đang Halt..."))).toBeTruthy();
    });
  });

  it("trading-live halt-failed", async () => {
    await liveWays({ halt: haltOf({ phase: "failed", key: "binance:main", error: { ...failure, code: "CONNECTOR_UNREACHABLE" } }) }, ({ t }) => {
      expect(screen.getByText(t("binance:main was not halted", "Chưa Halt được binance:main"))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeTruthy();
    });
  });

  it("trading-live halted", async () => {
    await liveWays({ state: full([bookOf(HALTED)]), halt: haltOf({}, "okx:main") }, ({ t }) => {
      expect(screen.getByText(t("okx:main is halted", "okx:main đã Halt"))).toBeTruthy();
      expect(noButton("Halt okx:main")).toBeNull();
      expect(screen.getByText(t("Resume in the account, on the PC", "Cho tiếp tục trong tài khoản, trên PC"))).toBeTruthy();
    });
  });
});

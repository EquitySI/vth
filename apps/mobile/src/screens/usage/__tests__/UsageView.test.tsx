import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import type { ReactNode } from "react";
import type { ScreenState } from "../../../design/contract/common";
import { PROVIDER_INITIALS } from "../../../design/contract/providers";
import { noop } from "../../../design/primitives/__tests__/harness";
import { Frame, NOW_ISO, inEveryWay as drawnInEveryWay, textOf, type Way } from "../../shared/__tests__/states";
import { emptyState, errorState, fullState, loadingState } from "../../shared/state";
import { UPDATE_COMPUTER } from "../../chat/client";
import { UsageView, type UsageViewProps } from "../UsageView";
import { usageOf, type Usage } from "../usage";
import { ANSWERS, answer, row } from "./answers";

// Each state of Usage on a phone and on a tablet, in English and in Vietnamese.

afterEach(cleanup);

const draw = (state: ScreenState<Usage>, over: Partial<UsageViewProps> = {}) => (
  <Frame address="/usage">
    <UsageView state={state} period="today" onPeriod={noop} onRetry={noop} {...over} />
  </Frame>
);
/** The initials on the badge of a harness are its name, so they are the same in every language. */
const inEveryWay = (element: ReactNode, check: (way: Way) => void | Promise<void>, { data, widths }: { data?: unknown; widths?: readonly number[] } = {}) =>
  drawnInEveryWay(element, check, { data: [PROVIDER_INITIALS, data], widths });
const full = (answers: Partial<typeof ANSWERS> = {}) => fullState(usageOf({ ...ANSWERS, ...answers }), NOW_ISO);
const failed = (code: string, message: string) => errorState<Usage>({ code, message, problems: [], retryable: true, command: "usage summary" });
const all = (answer: (typeof ANSWERS)["today"]) => full({ today: answer, week: answer, month: answer });

/** The figures as a person reads them: label, value, note. */
const figures = () => (screen.getByLabelText(/^(Usage of the period|Mức dùng trong giai đoạn)$/).children as Parameters<typeof textOf>[0][]).map(textOf);

const PERIODS = {
  today: { en: ["Cost 3.80 USD At list price", "Tokens 1.57M All kinds", "Turns 38 All agents"], vi: ["Chi phí 3.80 USD Theo giá niêm yết", "Token 1.57M Mọi loại", "Lượt 38 Mọi agent"] },
  week: {
    en: ["Cost 20.00 USD 17 turns without a price", "Tokens 8.26M All kinds", "Turns 217 3 more gave no figures"],
    vi: ["Chi phí 20.00 USD 17 lượt không có giá", "Token 8.26M Mọi loại", "Lượt 217 Thêm 3 lượt không có số liệu"],
  },
  month: {
    en: ["Cost 140.00 USD 90 turns without a price", "Tokens 57.8M All kinds", "Turns 1,491 12 more gave no figures"],
    vi: ["Chi phí 140.00 USD 90 lượt không có giá", "Token 57.8M Mọi loại", "Lượt 1,491 Thêm 12 lượt không có số liệu"],
  },
};

describe("the figures", () => {
  it.each(["today", "week", "month"] as const)("of the period %s", async (period) => {
    await inEveryWay(draw(full(), { period }), ({ locale }) => {
      expect(figures()).toEqual(PERIODS[period][locale]);
      const labels = { en: { today: "Today", week: "7 days", month: "30 days" }, vi: { today: "Hôm nay", week: "7 ngày", month: "30 ngày" } }[locale];
      expect(screen.getAllByRole("radio").map((radio) => [textOf(radio), radio.props.accessibilityState?.checked ?? radio.props["aria-checked"]])).toEqual(Object.entries(labels).map(([id, label]) => [label, id === period]));
    });
  });

  it("change with the period the person picks", async () => {
    const onPeriod = jest.fn();
    await inEveryWay(
      draw(full(), { onPeriod }),
      async ({ locale }) => {
        await fireEvent.press(screen.getByRole("radio", { name: locale === "vi" ? "30 ngày" : "30 days" }));
        expect(onPeriod).toHaveBeenLastCalledWith("month");
      },
      { widths: [390] },
    );
  });

  it("that nobody gave are not known, and never 0", async () => {
    const nothing = answer([row("grok", 5, { input_tokens: null, output_tokens: null, cache_tokens: null, cost_usd: null, cost_known: false })]);
    await inEveryWay(draw(all(nothing)), ({ locale }) => {
      expect(figures()).toEqual(
        locale === "vi"
          ? ["Chi phí Chưa biết Không có giá", "Token Chưa biết Không lượt nào cho biết", "Lượt 5 Mọi agent"]
          : ["Cost Not known No price", "Tokens Not known No turn said how many", "Turns 5 All agents"],
      );
    });
  });

  it("say that some turns have no price or no tokens when the computer does not say how many", async () => {
    const mixed = answer([row("claude", 10, { cost_known: false, output_tokens: null })]);
    await inEveryWay(draw(all(mixed)), ({ locale }) => {
      expect(figures().slice(0, 2)).toEqual(
        locale === "vi" ? ["Chi phí 1.00 USD Có lượt không có giá", "Token 410K Có lượt không cho biết"] : ["Cost 1.00 USD Some turns have no price", "Tokens 410K Some turns did not say"],
      );
    });
  });
});

describe("the harnesses", () => {
  it("each say that their use is not known: no limit, no bar and no percentage", async () => {
    await inEveryWay(draw(full()), ({ locale }) => {
      const [title, today, none] = locale === "vi" ? ["Các harness", "38 lượt hôm nay", "0 lượt hôm nay"] : ["Harnesses", "38 turns today", "0 turns today"];
      expect(screen.getByRole("header", { name: title })).toBeTruthy();
      expect(["claude", "codex", "pi"].map((name) => Boolean(screen.getByRole("header", { name })))).toEqual([true, true, true]);
      expect(screen.getAllByText(today)).toHaveLength(1);
      expect(screen.getAllByText(none)).toHaveLength(2);
      expect(screen.getAllByText(locale === "vi" ? "Harness không cho biết đã dùng bao nhiêu" : "The harness did not say how much is used")).toHaveLength(3);
      expect(screen.queryByRole("progressbar")).toBeNull();
      expect(screen.queryByText(/%|Example|Ví dụ|[Ll]imit|Hạn mức/)).toBeNull();
    });
  });

  it("have words in place of the key of one that the computer does not know", async () => {
    await inEveryWay(draw(all(answer([row("unknown", 1)]))), ({ locale }) => {
      expect(screen.getByRole("header", { name: locale === "vi" ? "Không rõ harness" : "Harness not known" })).toBeTruthy();
      expect(screen.queryByText("unknown")).toBeNull();
      expect(screen.getByText(locale === "vi" ? "1 lượt hôm nay" : "1 turn today")).toBeTruthy();
    });
  });

  it("have no list when no answer named one", async () => {
    await inEveryWay(draw(all(answer([], 2))), ({ locale }) => {
      expect(figures()[2]).toBe(locale === "vi" ? "Lượt 0 Thêm 2 lượt không có số liệu" : "Turns 0 2 more gave no figures");
      expect(screen.queryByRole("header", { name: /harness/i })).toBeNull();
    });
  });
});

describe("the other states", () => {
  const noFigures = () => expect(screen.queryByRole("radio")).toBeNull();

  it("loading, also when it takes long", async () => {
    for (const slow of [false, true]) {
      await inEveryWay(draw(loadingState<Usage>(slow)), ({ locale }) => {
        expect(screen.getByLabelText(locale === "vi" ? "Đang tải mức dùng" : "Loading the usage")).toBeTruthy();
        expect(Boolean(screen.queryByText(locale === "vi" ? "Vẫn đang xử lý..." : "Still working..."))).toBe(slow);
        noFigures();
      });
    }
  });

  it("no data yet", async () => {
    await inEveryWay(draw(emptyState(usageOf({ today: answer([]), week: answer([]), month: answer([]) }), NOW_ISO)), ({ locale }) => {
      expect(screen.getByRole("header", { name: locale === "vi" ? "Chưa dùng gì" : "Nothing is used yet" })).toBeTruthy();
      noFigures();
    });
  });

  it.each([
    ["offline", failed("NETWORK", "Cannot reach the PC."), { en: "Cannot reach the PC.", vi: "Không kết nối được PC." }],
    ["refused", failed("TOO_MANY_CALLS", "Too many calls at once. Try again in a moment."), null],
    ["an older vth", failed("FORBIDDEN_COMMAND", UPDATE_COMPUTER), { en: UPDATE_COMPUTER, vi: "Hãy cập nhật vth trên máy tính để làm việc này từ đây." }],
  ] as const)("%s, with the way to try again", async (_name, state, words) => {
    const onRetry = jest.fn();
    // What the computer said is shown as it said it.
    await inEveryWay(
      draw(state, { onRetry }),
      async ({ locale }) => {
        expect(screen.getByText(locale === "vi" ? "Không tải được mức dùng" : "The usage did not load")).toBeTruthy();
        expect(screen.getByText(words?.[locale] ?? state.error!.message)).toBeTruthy();
        noFigures();
        onRetry.mockClear();
        await fireEvent.press(screen.getByRole("button", { name: locale === "vi" ? "Thử lại" : "Try again" }));
        expect(onRetry).toHaveBeenCalledTimes(1);
      },
      { data: words === null ? state : undefined },
    );
  });

  it("old figures after a refresh that failed say that they are old", async () => {
    await inEveryWay(draw(errorState(failed("NETWORK", "Cannot reach the PC.").error!, full())), ({ locale }) => {
      expect(screen.getByText(locale === "vi" ? "Không làm mới được. Đây là số liệu cũ." : "Could not refresh. These are old numbers.")).toBeTruthy();
      expect(figures()).toEqual(PERIODS.today[locale]);
    });
  });
});

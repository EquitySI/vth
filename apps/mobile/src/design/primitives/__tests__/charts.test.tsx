import { act, fireEvent, screen } from "@testing-library/react-native";
import { LineChart, PriceChart, Sparkline, type ChartSeries } from "..";
import { HOLD_MS, LINGER_MS } from "../scrub";
import { MODES, renderIn } from "./harness";

const series: ChartSeries[] = [
  { id: "a", label: "Equity", color: "accent", points: [{ t: 1, v: 100 }, { t: 2, v: 110 }, { t: 3, v: 90 }] },
  { id: "b", label: "Start", color: "s2", points: [{ t: 1, v: 100 }, { t: 2, v: 100 }] },
];

const chart = (defaultPoint?: number, mode: "light" | "dark" = "light") =>
  renderIn(
    <LineChart name="equity" label="Equity from 100 to 90." series={series} yFormat={String} xFormat={(t) => `day ${t}`} valueFormat={(v) => `${v} USDT`} defaultPoint={defaultPoint} />,
    mode,
  );

const touch = (x: number, y = 10) => ({ nativeEvent: { locationX: x, locationY: y, pageX: x, pageY: y } });
const plot = () => screen.getByLabelText("Values of equity");

describe("a chart's readout", () => {
  it.each(MODES)("is read by the screen reader's adjust action in the %s theme", async (mode) => {
    await chart(undefined, mode);
    expect(plot().props.accessibilityValue.text).toBe("No point picked. Use the arrow keys.");
    await fireEvent(plot(), "accessibilityAction", { nativeEvent: { actionName: "decrement" } });
    expect(plot().props.accessibilityValue.text).toBe("day 3");
    await fireEvent(plot(), "accessibilityAction", { nativeEvent: { actionName: "decrement" } });
    expect(plot().props.accessibilityValue.text).toBe("day 2");
  });

  it("starts on the point it is given", async () => {
    await chart(0);
    expect(plot().props.accessibilityValue.text).toBe("day 1");
  });
});

describe("press and hold", () => {
  const draw = async () => {
    await chart();
    await fireEvent(plot(), "layout", { nativeEvent: { layout: { width: 300, height: 200, x: 0, y: 0 } } });
  };

  it("reads nothing on a tap", async () => {
    jest.useFakeTimers();
    try {
      await draw();
      await fireEvent(plot(), "responderGrant", touch(150));
      await act(async () => {
        jest.advanceTimersByTime(HOLD_MS - 1);
      });
      await fireEvent(plot(), "responderRelease");
      await act(async () => {
        jest.advanceTimersByTime(HOLD_MS * 2);
      });
      expect(plot().props.accessibilityValue.text).toBe("No point picked. Use the arrow keys.");
    } finally {
      jest.useRealTimers();
    }
  });

  it("reads the point under a held finger, follows it, and stays 2 s after the lift", async () => {
    jest.useFakeTimers();
    try {
      await draw();
      await fireEvent(plot(), "responderGrant", touch(1));
      await act(async () => {
        jest.advanceTimersByTime(HOLD_MS);
      });
      expect(plot().props.accessibilityValue.text).toBe("day 1");
      await fireEvent(plot(), "responderMove", touch(299));
      expect(plot().props.accessibilityValue.text).toBe("day 3");
      await fireEvent(plot(), "responderRelease");
      await act(async () => {
        jest.advanceTimersByTime(LINGER_MS - 1);
      });
      expect(plot().props.accessibilityValue.text).toBe("day 3");
      await act(async () => {
        jest.advanceTimersByTime(1);
      });
      expect(plot().props.accessibilityValue.text).toBe("No point picked. Use the arrow keys.");
    } finally {
      jest.useRealTimers();
    }
  });

  it("leaves a swipe to scroll the page", async () => {
    jest.useFakeTimers();
    try {
      await draw();
      await fireEvent(plot(), "responderGrant", touch(150, 10));
      await fireEvent(plot(), "responderMove", touch(150, 60));
      await act(async () => {
        jest.advanceTimersByTime(HOLD_MS * 2);
      });
      expect(plot().props.accessibilityValue.text).toBe("No point picked. Use the arrow keys.");
    } finally {
      jest.useRealTimers();
    }
  });

  it("holds the page still only while the finger is held", async () => {
    jest.useFakeTimers();
    try {
      await draw();
      await fireEvent(plot(), "responderGrant", touch(150));
      expect(plot().props.onResponderTerminationRequest()).toBe(true);
      await act(async () => {
        jest.advanceTimersByTime(HOLD_MS);
      });
      expect(plot().props.onResponderTerminationRequest()).toBe(false);
    } finally {
      jest.useRealTimers();
    }
  });
});

describe("a sparkline and a price chart", () => {
  it.each(MODES)("draw in the %s theme, the price chart reading a candle by the adjust action", async (mode) => {
    const t0 = Date.UTC(2026, 11, 1);
    await renderIn(
      <>
        <Sparkline label="Equity" values={[1, 2, 3]} format={String} />
        <PriceChart
          label="Bars"
          name="BTC"
          bars={[0, 1, 2].map((at) => ({ t: t0 + at * 3_600_000, open: 1, high: 2, low: 0.5, close: at === 1 ? null : 1.5, volume: 10 }))}
          priceFormat={(v) => `${v} USDT`}
          volumeFormat={String}
          axisFormat={String}
          xFormat={String}
        />
      </>,
      mode,
    );
    const control = screen.getByLabelText("Values of BTC");
    await fireEvent(control, "accessibilityAction", { nativeEvent: { actionName: "decrement" } });
    expect(control.props.accessibilityValue.text).toContain("UTC");
  });

  it("says there are no bars to draw", async () => {
    await renderIn(<PriceChart label="Bars" name="BTC" bars={[]} priceFormat={String} volumeFormat={String} axisFormat={String} xFormat={String} />);
    expect(screen.getByText("No bars to draw")).toBeTruthy();
  });
});

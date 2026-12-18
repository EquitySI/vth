import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { useT } from "../../i18n";
import { Button, Segmented } from "./controls";
import css from "./candlechart.module.css";
import { canLog, changeAt, clampWindow, fitWindow, MAX_DRAWN, panWindow, priceScale, rangeWindow, thin, zoomWindow, type Window } from "./candles";
import { Icon } from "./icons";
import { pointerTime } from "./pointer";
import type { PriceBar } from "./pricechart";

// A chart of price bars for one symbol, made the way a trading chart is: candles (hollow when a bar closed at or above its
// open, filled when below, so the two differ by more than colour) or a line, the volume under them on the same x axis, a
// crosshair with a card (time, open, high, low, close, volume, change), a line and a label at the last price, the wheel or
// the + and - buttons zoom, a drag pans, Fit shows everything, ranges (1D, 1W, 1M, 3M, All), and a log or a linear price scale.
// At most 1,000 candles are drawn: a longer series is bucketed first.

export interface CandleChartProps {
  /** What the chart says in words, for screen readers. */
  label: string;
  /** What is drawn, in a few words ("BTCUSDT bars"): names the control that reads its values. */
  name: string;
  bars: readonly PriceBar[];
  priceFormat: (value: number) => string;
  volumeFormat: (value: number) => string;
  /** A short price for the price axis and the tags on it, with no unit: the axis is narrow. */
  axisFormat: (value: number) => string;
  /** A short volume for the volume axis; the price axis format when not given. */
  volumeAxisFormat?: ((value: number) => string) | undefined;
  xFormat: (t: number) => string;
  height?: number | undefined;
  volumeHeight?: number | undefined;
  /** The view at first: the gallery draws a zoomed chart with it. */
  defaultWindow?: Window | undefined;
  /** The candle read before anyone points, as a share along the view at first: 0 the first candle, 1 the last. */
  defaultPoint?: number | undefined;
  defaultKind?: "candles" | "line" | undefined;
  defaultScale?: "linear" | "log" | undefined;
}

const DAY = 86_400_000;
/** The bars in view at first: the latest ones. Fit shows them all. */
const FIRST_VIEW = 120;
const RANGES = [
  { id: "1D", span: DAY },
  { id: "1W", span: 7 * DAY },
  { id: "1M", span: 30 * DAY },
  { id: "3M", span: 90 * DAY },
] as const;

/** "+0.31 %", "-0.12 %": a fraction with its sign. */
const changeText = (value: number): string => `${value > 0 ? "+" : value < 0 ? "-" : ""}${Math.abs(value * 100).toFixed(2)}\u00a0%`;

const FIELDS = [
  ["Open", "open"],
  ["High", "high"],
  ["Low", "low"],
  ["Close", "close"],
  ["Volume", "volume"],
] as const;

const same = (a: Window, b: Window) => a.start === b.start && a.count === b.count;

export function CandleChart(props: CandleChartProps) {
  const t = useT();
  const { label, axisFormat, xFormat, height = 280, volumeHeight = 72 } = props;
  const bars = thin(props.bars, MAX_DRAWN);
  const total = bars.length;
  const [view, setView] = useState<Window>(() => clampWindow(props.defaultWindow ?? { start: total - FIRST_VIEW, count: FIRST_VIEW }, total));
  const [point, setPoint] = useState<number | null>(() => {
    if (props.defaultPoint === undefined || total === 0) {
      return null;
    }
    const first = clampWindow(props.defaultWindow ?? { start: total - FIRST_VIEW, count: FIRST_VIEW }, total);
    return first.start + Math.round(Math.min(1, Math.max(0, props.defaultPoint)) * (first.count - 1));
  });
  const [overY, setOverY] = useState<number | null>(null);
  const [kind, setKind] = useState<"candles" | "line">(props.defaultKind ?? "candles");
  const logAble = canLog(bars);
  const [scale, setScale] = useState<"linear" | "log">(props.defaultScale ?? "linear");
  const area = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; start: number; moved: boolean } | null>(null);
  const live = useRef({ view, total });
  useEffect(() => {
    live.current = { view, total };
  });

  // A new series (another symbol) shows all of it again.
  const first = props.bars[0]?.t;
  const length = props.bars.length;
  const lastSeen = useRef({ first, length });
  useEffect(() => {
    if (lastSeen.current.first !== first || lastSeen.current.length !== length) {
      lastSeen.current = { first, length };
      setView(clampWindow({ start: total - FIRST_VIEW, count: FIRST_VIEW }, total));
      setPoint(null);
    }
  }, [first, length, total]);

  // The wheel zooms around the pointer. React cannot refuse a wheel (its listener is passive), so this one is added by hand.
  useEffect(() => {
    const element = area.current;
    if (!element) {
      return undefined;
    }
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const box = element.getBoundingClientRect();
      const anchor = box.width > 0 ? Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)) : 0.5;
      const now = live.current;
      setView(zoomWindow(now.view, now.total, event.deltaY < 0 ? 1.25 : 0.8, anchor));
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, [total]);

  const win = clampWindow(view, total);
  const shown = bars.slice(win.start, win.start + win.count);
  const count = shown.length;
  const log = scale === "log" && logAble;
  const price = priceScale(shown, log);
  const slot = 100 / Math.max(1, count);
  const x = (i: number) => (i + 0.5) * slot;
  const most = Math.max(1, ...shown.map((bar) => bar.volume ?? 0));
  const lastBar = bars[total - 1];
  const lastClose = lastBar?.close ?? null;
  const lastUp = lastClose !== null && lastBar !== undefined && lastBar.open !== null ? lastClose >= lastBar.open : true;
  const lastY = lastClose === null ? null : price.y(lastClose);
  const rel = point === null ? null : point - win.start;
  const reading = point === null ? undefined : bars[point];
  const inView = rel !== null && rel >= 0 && rel < count;

  const indexAt = (clientX: number): number | null => {
    const box = area.current?.getBoundingClientRect();
    if (!box || box.width === 0 || count === 0) {
      return null;
    }
    const share = Math.min(1, Math.max(0, (clientX - box.left) / box.width));
    return win.start + Math.min(count - 1, Math.floor(share * count));
  };

  const onDown = (event: PointerEvent<HTMLDivElement>) => {
    drag.current = { x: event.clientX, start: win.start, moved: false };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };
  const onMove = (event: PointerEvent<HTMLDivElement>) => {
    const held = drag.current;
    const box = area.current?.getBoundingClientRect();
    if (held && box && box.width > 0) {
      const dx = event.clientX - held.x;
      if (Math.abs(dx) > 3) {
        held.moved = true;
      }
      if (held.moved) {
        setView(clampWindow({ count: win.count, start: held.start - (dx / box.width) * win.count }, total));
      }
    }
    setPoint(indexAt(event.clientX));
    if (box && box.height > 0) {
      setOverY(Math.min(100, Math.max(0, ((event.clientY - box.top) / Math.min(box.height, height)) * 100)));
    }
  };
  const onUp = (event: PointerEvent<HTMLDivElement>) => {
    drag.current = null;
    event.currentTarget.releasePointerCapture?.(event.pointerId);
  };
  const onLeave = (event: PointerEvent<HTMLDivElement>) => {
    if (event.pointerType === "mouse" && !drag.current) {
      setPoint(null);
      setOverY(null);
    }
  };

  const zoom = (factor: number) => setView(zoomWindow(win, total, factor));
  const onKey = (event: KeyboardEvent) => {
    const at = point ?? total - 1;
    const move = (to: number) => {
      const next = Math.min(total - 1, Math.max(0, to));
      setPoint(next);
      setOverY(null);
      // The candle read stays in view.
      if (next < win.start) {
        setView(panWindow(win, total, next - win.start));
      } else if (next >= win.start + win.count) {
        setView(panWindow(win, total, next - (win.start + win.count - 1)));
      }
    };
    if (event.key === "ArrowLeft" || event.key === "ArrowDown") {
      event.preventDefault();
      move(point === null ? total - 1 : at - 1);
    } else if (event.key === "ArrowRight" || event.key === "ArrowUp") {
      event.preventDefault();
      move(point === null ? total - 1 : at + 1);
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      move(event.key === "Home" ? 0 : total - 1);
    } else if (event.key === "+" || event.key === "=") {
      event.preventDefault();
      zoom(1.25);
    } else if (event.key === "-" || event.key === "_") {
      event.preventDefault();
      zoom(0.8);
    } else if (event.key === "Escape" && point !== null) {
      event.preventDefault();
      setPoint(null);
    }
  };

  if (total === 0) {
    return (
      <div className={css.nothing} style={{ height }} role="img" aria-label={label}>
        {t("No bars to draw")}
      </div>
    );
  }

  const head = reading ? pointerTime(reading.t, reading.last, reading.bars) : [];
  const change = reading && point !== null ? changeAt(bars, point) : null;
  const words = reading
    ? `${head.join(", ")}. ${FIELDS.map(([field, key]) => `${t(field)} ${reading[key] === null ? "-" : key === "volume" ? props.volumeFormat(reading[key] ?? 0) : props.priceFormat(reading[key] ?? 0)}`).join("; ")}${change === null ? "" : `; ${t("Change")} ${changeText(change)}`}`
    : t("No candle picked. Use the arrow keys. Plus and minus zoom.");
  const xTicks = [0, 0.33, 0.66, 1].map((share) => shown[Math.min(count - 1, Math.round(share * (count - 1)))]?.t ?? 0);
  const crossY = overY !== null ? overY : reading && reading.close !== null && inView ? price.y(reading.close) : null;
  const crossPrice = crossY === null ? null : price.price(crossY);
  const active = (id: (typeof RANGES)[number]["id"] | "All") => same(win, id === "All" ? fitWindow(total) : rangeWindow(bars, RANGES.find((range) => range.id === id)?.span ?? 0));

  return (
    <figure className={css.chart} data-kind={kind}>
      <div className={css.toolbar} role="toolbar" aria-label={t("Chart tools")}>
        <div className={css.group}>
          {[...RANGES.map((range) => range.id), "All" as const].map((id) => (
            <Button key={id} variant="ghost" size="sm" label={id} context={id === "All" ? "bars" : "range"} pressed={active(id)} onPress={() => setView(id === "All" ? fitWindow(total) : rangeWindow(bars, RANGES.find((range) => range.id === id)?.span ?? 0))} />
          ))}
        </div>
        <div className={css.group}>
          <Button variant="ghost" size="sm" icon="minus" iconOnly label="Zoom out" onPress={() => zoom(0.8)} disabled={win.count >= total} />
          <Button variant="ghost" size="sm" icon="plus" iconOnly label="Zoom in" onPress={() => zoom(1.25)} />
          <Button variant="ghost" size="sm" icon="fit" label="Fit" onPress={() => setView(fitWindow(total))} disabled={win.count >= total} />
        </div>
        <div className={css.group}>
          <Segmented
            size="sm"
            label="Chart type"
            value={kind}
            options={[
              { value: "candles", label: "Candles" },
              { value: "line", label: "Line" },
            ]}
            onChange={(value) => setKind(value === "line" ? "line" : "candles")}
          />
          <Segmented
            size="sm"
            label="Price scale"
            value={log ? "log" : "linear"}
            options={[
              { value: "linear", label: "Linear" },
              { value: "log", label: "Log", disabled: !logAble },
            ]}
            onChange={(value) => setScale(value === "log" ? "log" : "linear")}
          />
        </div>
      </div>
      <div className={css.row}>
        <div className={css.yAxis} aria-hidden="true">
          <div className={css.ticks} style={{ height }}>
            {price.ticks.map((v) => (
              <span key={v} className={css.tick} style={{ top: `${price.y(v)}%` }}>
                {axisFormat(v)}
              </span>
            ))}
            {lastY !== null && lastClose !== null && lastY >= 0 && lastY <= 100 ? (
              <span className={css.tag} data-way={lastUp ? "up" : "down"} style={{ top: `${lastY}%` }}>
                {axisFormat(lastClose)}
              </span>
            ) : null}
            {crossPrice !== null && crossY !== null ? (
              <span className={css.tag} data-way="cross" style={{ top: `${crossY}%` }}>
                {axisFormat(crossPrice)}
              </span>
            ) : null}
          </div>
          <div className={`${css.ticks} ${css.lower}`} style={{ height: volumeHeight }}>
            <span className={css.tick} style={{ top: "10%" }}>
              {(props.volumeAxisFormat ?? axisFormat)(most)}
            </span>
          </div>
        </div>
        <div ref={area} className={css.plot} onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp} onPointerLeave={onLeave}>
          <div role="img" aria-label={label}>
            <svg className={css.svg} style={{ height }} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              {price.ticks.map((v) => (
                <line key={v} x1="0" x2="100" y1={price.y(v)} y2={price.y(v)} className={css.grid} />
              ))}
              {kind === "line" ? (
                <polyline
                  className={css.path}
                  points={shown.flatMap((bar, i) => (bar.close === null ? [] : [`${x(i)},${price.y(bar.close)}`])).join(" ")}
                />
              ) : (
                shown.map((bar, i) => {
                  if (bar.open === null || bar.close === null || bar.high === null || bar.low === null) {
                    return null;
                  }
                  const up = bar.close >= bar.open;
                  const top = price.y(Math.max(bar.open, bar.close));
                  const body = Math.max(0.4, price.y(Math.min(bar.open, bar.close)) - top);
                  return (
                    <g key={bar.t} className={up ? css.up : css.down}>
                      <line x1={x(i)} x2={x(i)} y1={price.y(bar.high)} y2={top} className={css.wick} />
                      <line x1={x(i)} x2={x(i)} y1={top + body} y2={price.y(bar.low)} className={css.wick} />
                      <rect x={x(i) - slot * 0.35} y={top} width={slot * 0.7} height={body} className={css.body} />
                    </g>
                  );
                })
              )}
              {lastY !== null && lastY >= 0 && lastY <= 100 ? <line x1="0" x2="100" y1={lastY} y2={lastY} className={css.last} data-way={lastUp ? "up" : "down"} /> : null}
              {crossY !== null && inView ? <line x1="0" x2="100" y1={crossY} y2={crossY} className={css.cross} /> : null}
            </svg>
            <svg className={`${css.svg} ${css.lower}`} style={{ height: volumeHeight }} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              <line x1="0" x2="100" y1="100" y2="100" className={css.grid} />
              {shown.map((bar, i) =>
                bar.volume === null ? null : (
                  <rect
                    key={bar.t}
                    x={x(i) - slot * 0.35}
                    y={100 - (bar.volume / most) * 90}
                    width={slot * 0.7}
                    height={(bar.volume / most) * 90}
                    className={css.volume}
                    data-way={bar.close !== null && bar.open !== null && bar.close < bar.open ? "down" : "up"}
                  />
                ),
              )}
            </svg>
          </div>
          <div
            className={css.scrub}
            role="slider"
            tabIndex={0}
            aria-label={`${t("Values of")} ${props.name}`}
            aria-valuemin={1}
            aria-valuemax={Math.max(1, total)}
            aria-valuenow={(point ?? total - 1) + 1}
            aria-valuetext={words}
            onKeyDown={onKey}
          />
          {reading && inView && rel !== null ? (
            <>
              <span className={css.crosshair} style={{ insetInlineStart: `${x(rel)}%` }} aria-hidden="true" />
              <div className={css.readout} data-side={x(rel) < 50 ? "end" : "start"} aria-hidden="true">
                {head.map((line) => (
                  <span key={line} className={css.muted}>
                    {line}
                  </span>
                ))}
                {FIELDS.map(([field, key]) => (
                  <span key={field} className={css.pair}>
                    <span>{t(field)}</span>
                    <span className={css.value}>{reading[key] === null ? "-" : key === "volume" ? props.volumeFormat(reading[key] ?? 0) : props.priceFormat(reading[key] ?? 0)}</span>
                  </span>
                ))}
                {change === null ? null : (
                  <span className={css.pair}>
                    <span>{t("Change")}</span>
                    <span className={css.value} data-way={change > 0 ? "up" : change < 0 ? "down" : "flat"}>
                      {change === 0 ? null : <Icon name={change > 0 ? "arrowUp" : "arrowDown"} size={14} />}
                      {changeText(change)}
                    </span>
                  </span>
                )}
              </div>
            </>
          ) : null}
        </div>
      </div>
      <div className={css.xAxis} aria-hidden="true">
        {xTicks.map((tick, i) => (
          <span key={`${i}:${tick}`} className={css.xTick}>
            {xFormat(tick)}
          </span>
        ))}
      </div>
      <figcaption className={css.key}>
        {t("Hollow candle: closed at or above its open. Filled: closed below it. Bars under it: volume. Drag to move, wheel or + and - to zoom.")}
      </figcaption>
    </figure>
  );
}

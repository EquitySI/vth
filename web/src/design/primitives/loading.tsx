import { useEffect, useRef } from "react";
import { useT } from "../../i18n";
import { useDevice } from "./device";
import css from "./loading.module.css";

// The shared loading parts (docs/loading.md): one component, one shape per kind of content. The bars are drawings
// and hidden from a screen reader; each part has its name, and only the first part of a load says "Loading".

export type LoadingShape =
  | "rows"
  | "table"
  | "grouped"
  | "figures"
  | "cards"
  | "detail"
  | "chart"
  | "text"
  | "code"
  | "chat";

export interface SkeletonProps {
  /** What is loading ("Loading the runs"): the part's name. */
  label: string;
  /** The shape of the content that is on its way. On the phone and the tablet `rows` and `table` are grouped rows. */
  shape?: LoadingShape | undefined;
  /** How many rows, lines, figures, cards or messages. */
  rows?: number | undefined;
  /** The wait is long: say so under the placeholders ("Still working..."). */
  slow?: boolean | undefined;
  slowText?: string | undefined;
}

const COUNT: Record<LoadingShape, number> = {
  rows: 4,
  table: 5,
  grouped: 4,
  figures: 4,
  cards: 3,
  detail: 6,
  chart: 1,
  text: 4,
  code: 8,
  chat: 3,
};

/** Widths that repeat down a list, so it reads as words and not as a block. */
const WIDTHS = ["w80", "w60", "w90", "w50", "w70"] as const;
const width = (index: number) => css[WIDTHS[index % WIDTHS.length] ?? "w80"];

function list(count: number) {
  return Array.from({ length: count }, (_, index) => index);
}

function Bar({ className }: { className?: string | undefined }) {
  return <span className={className ? `${css.bar} ${className}` : css.bar} />;
}

function Drawing({ shape, count }: { shape: LoadingShape; count: number }) {
  switch (shape) {
    case "rows":
      return (
        <div className={css.rows}>
          {list(count).map((index) => (
            <Bar key={index} className={`${css.row} ${width(index)}`} />
          ))}
        </div>
      );
    case "table":
      return (
        <div className={css.table}>
          {list(count + 1).map((index) => (
            <div key={index} className={css.tableRow} data-head={index === 0 || undefined}>
              <Bar className={`${css.line} ${width(index)}`} />
              <Bar className={`${css.line} ${width(index + 2)}`} />
              <Bar className={`${css.line} ${width(index + 4)}`} />
              <Bar className={`${css.line} ${width(index + 1)}`} />
              <Bar className={`${css.line} ${width(index + 3)}`} />
            </div>
          ))}
        </div>
      );
    case "grouped":
      return (
        <div className={css.grouped}>
          {list(count).map((index) => (
            <div key={index} className={css.groupedRow}>
              <Bar className={css.dot} />
              <span className={css.groupedText}>
                <Bar className={`${css.line} ${width(index)}`} />
                <Bar className={`${css.small} ${width(index + 3)}`} />
              </span>
              <Bar className={css.trail} />
            </div>
          ))}
        </div>
      );
    case "figures":
      return (
        <div className={css.figures}>
          {list(count).map((index) => (
            <div key={index} className={css.figure}>
              <Bar className={`${css.small} ${width(index + 1)}`} />
              <Bar className={`${css.value} ${width(index + 3)}`} />
            </div>
          ))}
        </div>
      );
    case "cards":
      return (
        <div className={css.cards}>
          {list(count).map((index) => (
            <div key={index} className={css.card}>
              <Bar className={`${css.value} ${width(index + 1)}`} />
              <Bar className={`${css.small} ${width(index)}`} />
              <Bar className={`${css.small} ${width(index + 2)}`} />
              <Bar className={`${css.small} ${width(index + 3)}`} />
            </div>
          ))}
        </div>
      );
    case "detail":
      return (
        <div className={css.detail}>
          <Bar className={css.title} />
          <Bar className={`${css.small} ${css.subtitle}`} />
          <div className={css.facts}>
            {list(count).map((index) => (
              <div key={index} className={css.fact}>
                <Bar className={`${css.small} ${width(index + 3)}`} />
                <Bar className={`${css.line} ${width(index)}`} />
              </div>
            ))}
          </div>
        </div>
      );
    case "chart":
      return (
        <div className={css.chart}>
          <div className={css.axis}>
            {list(4).map((index) => (
              <Bar key={index} className={css.tick} />
            ))}
          </div>
          <div className={css.plot}>
            {list(4).map((index) => (
              <span key={index} className={css.gridline} />
            ))}
            <Bar className={css.area} />
          </div>
          <div className={css.dates}>
            {list(5).map((index) => (
              <Bar key={index} className={css.tick} />
            ))}
          </div>
        </div>
      );
    case "text":
      return (
        <div className={css.text}>
          {list(count).map((index) => (
            <Bar key={index} className={`${css.line} ${index === count - 1 ? css.w50 : width(index + 2)}`} />
          ))}
        </div>
      );
    case "code":
      return (
        <div className={css.code}>
          {list(count).map((index) => (
            <div key={index} className={css.codeLine}>
              <Bar className={css.gutter} />
              <Bar className={`${css.small} ${width(index + 1)}`} />
            </div>
          ))}
        </div>
      );
    case "chat":
      return (
        <div className={css.chat}>
          {list(count).map((index) => (
            <div key={index} className={css.turn}>
              <div className={css.asked}>
                <Bar className={`${css.line} ${width(index + 1)}`} />
              </div>
              <div className={css.reply}>
                <Bar className={`${css.line} ${width(index + 2)}`} />
                <Bar className={`${css.line} ${width(index)}`} />
                <Bar className={`${css.line} ${width(index + 3)}`} />
              </div>
            </div>
          ))}
        </div>
      );
  }
}

/** How many parts are on the page: the first of a load speaks, the ones that join it do not. */
let parts = 0;

/** Placeholders shaped like the content while it loads. */
export function Skeleton({ label, shape = "rows", rows, slow = false, slowText = "Still working..." }: SkeletonProps) {
  const { platform } = useDevice();
  const t = useT();
  const drawn = platform === "app" && (shape === "rows" || shape === "table") ? "grouped" : shape;
  const root = useRef<HTMLDivElement>(null);
  const word = useRef<HTMLSpanElement>(null);
  const loading = t("Loading");
  useEffect(() => {
    const first = parts === 0;
    parts += 1;
    // The word goes into a region that is already there, which is what a screen reader reads out.
    if (first && root.current && word.current) {
      root.current.setAttribute("aria-live", "polite");
      word.current.textContent = loading;
    }
    return () => {
      parts -= 1;
    };
  }, [loading]);
  return (
    <div ref={root} className={css.part} role="status" aria-live="off" aria-label={label} aria-busy="true" data-shape={drawn}>
      <span ref={word} className={css.hidden} />
      <div className={css.drawing} aria-hidden="true">
        <Drawing shape={drawn} count={rows ?? COUNT[drawn]} />
      </div>
      {slow ? (
        <span className={css.slow}>
          <span className={css.slowDot} aria-hidden="true" />
          {slowText}
        </span>
      ) : null}
    </div>
  );
}

/** The placeholder of one figure whose label is already there: a bar where the number will be. */
export function FigureBar() {
  return (
    <>
      <span className={`${css.bar} ${css.figureBar}`} aria-hidden="true" />
      <span className={css.hidden}>Loading</span>
    </>
  );
}

/** A small spinner with a label for screen readers: a control is waiting for its answer. */
export function Spinner({ label }: { label: string }) {
  return <span className={css.spinner} role="status" aria-label={label} />;
}

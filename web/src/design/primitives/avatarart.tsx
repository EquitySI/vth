import type { AvatarArt } from "../contract/agents";
import { hashOf, initialsOf, markOf, tintOf } from "./avatar";
import css from "./avatarart.module.css";

// The drawings of an agent's picture (UX-05 A1): eight styles of generated mark, each drawn from a hash of its seed in
// one colour that follows `currentColor`, and the mock picture an upload becomes. Both are 24 x 24 and have no colour of
// their own: the tint behind them is the avatar's.

export const ART_STYLE_NAMES = ["Cells", "Rings", "Bars", "Dots", "Waves", "Tiles", "Petals", "Initials"] as const;

/** The tint (0 to 5) the art has: its own, or the seed's. */
export const artTint = (art: Pick<AvatarArt, "tint" | "seed">): number => art.tint ?? tintOf(art.seed);

/** A small stream of numbers from one hash: the same seed gives the same drawing everywhere. */
function stream(seed: string) {
  let state = hashOf(seed) || 1;
  return (to: number): number => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return (state >>> 8) % to;
  };
}

function Cells({ seed }: { seed: string }) {
  const cells = markOf(seed);
  const SHAPES = [
    "M6 1a5 5 0 1 0 0 10A5 5 0 0 0 6 1Z",
    "M1.5 1.5h9v9h-9Z",
    "M0 12V0a12 12 0 0 1 12 12Z",
    "M6 0.5 11.5 6 6 11.5 0.5 6Z",
    "M0 12a6 6 0 0 1 12 0Z",
    "M0 3h12v6H0Z",
  ];
  return (
    <>
      {cells.map((cell, at) => (
        <path key={at} d={SHAPES[cell.shape]} fill="currentColor" transform={`translate(${(at % 2) * 12} ${Math.floor(at / 2) * 12}) rotate(${cell.turn * 90} 6 6)`} />
      ))}
    </>
  );
}

function Rings({ seed }: { seed: string }) {
  const next = stream(seed);
  const count = 2 + next(2);
  return (
    <>
      {Array.from({ length: count }, (_, at) => (
        <circle key={at} cx={12 + (next(3) - 1)} cy={12 + (next(3) - 1)} r={9 - at * (8 / count)} fill="none" stroke="currentColor" strokeWidth={1.4 + next(2) * 0.8} />
      ))}
      <circle cx="12" cy="12" r="2" fill="currentColor" />
    </>
  );
}

function Bars({ seed }: { seed: string }) {
  const next = stream(seed);
  return (
    <>
      {[2, 7.5, 13, 18.5].map((x) => {
        const height = 6 + next(15);
        return <rect key={x} x={x} y={22 - height} width="3.5" height={height} rx="1" fill="currentColor" />;
      })}
    </>
  );
}

function Dots({ seed }: { seed: string }) {
  const next = stream(seed);
  const sizes = [0, 1, 2, 3, 4].map(() => 1.2 + next(4) * 0.8);
  const at = [4, 12, 20];
  return (
    <>
      {at.flatMap((y, row) => at.map((x, col) => <circle key={`${row}${col}`} cx={x} cy={y} r={sizes[Math.abs(col - 1) + Math.abs(row - 1)] ?? 2} fill="currentColor" />))}
    </>
  );
}

function Waves({ seed }: { seed: string }) {
  const next = stream(seed);
  return (
    <>
      {[7, 12, 17].map((y) => {
        const amp = 2 + next(3);
        return <path key={y} d={`M2 ${y} q 5 ${-amp * 2} 10 0 t 10 0`} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />;
      })}
    </>
  );
}

function Tiles({ seed }: { seed: string }) {
  const next = stream(seed);
  const grid: boolean[][] = Array.from({ length: 5 }, () => [next(2) === 1, next(2) === 1, next(2) === 1]);
  // The left three columns are drawn; the right two mirror them, so every mark is symmetric.
  const cells = grid.flatMap((row, y) => [0, 1, 2, 3, 4].map((x) => ({ x, y, on: row[x < 3 ? x : 4 - x] === true })));
  return (
    <>
      {cells
        .filter((cell) => cell.on)
        .map((cell) => (
          <rect key={`${cell.x}-${cell.y}`} x={2.2 + cell.x * 3.9} y={2.2 + cell.y * 3.9} width="3.5" height="3.5" rx="0.8" fill="currentColor" />
        ))}
    </>
  );
}

function Petals({ seed }: { seed: string }) {
  const next = stream(seed);
  const count = 5 + next(4);
  return (
    <>
      {Array.from({ length: count }, (_, at) => (
        <ellipse key={at} cx="12" cy="6.2" rx="2.4" ry="4.6" fill="currentColor" transform={`rotate(${(360 / count) * at} 12 12)`} />
      ))}
      <circle cx="12" cy="12" r="1.8" fill="currentColor" />
    </>
  );
}

function Initials({ seed }: { seed: string }) {
  const text = initialsOf(seed) || "?";
  return (
    <text x="12" y="16.4" textAnchor="middle" fontSize="12" fontWeight="700" fill="currentColor" fontFamily="inherit">
      {text}
    </text>
  );
}

const STYLES = [Cells, Rings, Bars, Dots, Waves, Tiles, Petals, Initials] as const;

export interface ArtMarkProps {
  style: number;
  seed: string;
}

/** The generated mark of a style, in the colour of the text around it. */
export function ArtMark({ style, seed }: ArtMarkProps) {
  const Draw = STYLES[((style % STYLES.length) + STYLES.length) % STYLES.length] ?? Cells;
  return (
    <svg className={css.mark} viewBox="0 0 24 24" focusable="false" aria-hidden="true">
      <Draw seed={seed.trim().toLowerCase() || "agent"} />
    </svg>
  );
}

export interface PictureMockProps {
  /** The picture's file name: it decides the scene. */
  name: string;
  /** 1 to 3, and the centre of the crop from -1 to 1. */
  zoom?: number | undefined;
  x?: number | undefined;
  y?: number | undefined;
}

/** The mock picture a chosen or pasted file becomes: a hill, a sun and a sky seeded by the file's name. No file is read. */
export function PictureMock({ name, zoom = 1, x = 0, y = 0 }: PictureMockProps) {
  const next = stream(name);
  const sun = { cx: 8 + next(16), cy: 5 + next(6), r: 2 + next(3) };
  const hill = 13 + next(5);
  const tint = tintOf(name);
  const scale = Math.max(1, zoom);
  return (
    <svg className={css.picture} data-tint={tint} viewBox="0 0 24 24" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">
      <g transform={`translate(${12 - 12 * scale - x * 6 * (scale - 1)} ${12 - 12 * scale - y * 6 * (scale - 1)}) scale(${scale})`}>
        <rect className={css.sky} width="24" height="24" />
        <circle className={css.sun} cx={sun.cx} cy={sun.cy} r={sun.r} />
        <path className={css.far} d={`M0 ${hill - 2} q 6 -6 12 0 t 12 0 V24 H0Z`} />
        <path className={css.near} d={`M0 ${hill + 3} q 8 -7 14 -1 t 10 1 V24 H0Z`} />
      </g>
    </svg>
  );
}

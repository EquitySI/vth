import Svg, { Circle, Ellipse, G, Path, Rect, Text as SvgText } from "react-native-svg";
import { AVATAR_TINTS } from "../contract/agents";

// The drawings of an agent's picture: eight styles of generated mark, each drawn from a hash of its seed in one colour. The
// same seed gives the same drawing on every client. They are 24 x 24 and have no colour of their own.

/** A 32-bit number that is the same for the same name, whatever its case or outer spaces. */
export function hashOf(name: string): number {
  let hash = 5381;
  for (const char of name.trim().toLowerCase()) {
    hash = (hash * 33 + (char.codePointAt(0) ?? 0)) >>> 0;
  }
  return hash;
}

/** Which of the six tints the name has. */
export const tintOf = (name: string): number => hashOf(name) % AVATAR_TINTS;

/** The first letter of the first two words, or the first two letters of one word. */
export function initialsOf(name: string): string {
  const words = name.trim().split(/[\s\-_./]+/).filter(Boolean);
  const letters = words.length > 1 ? words.slice(0, 2).map((word) => Array.from(word)[0] ?? "") : Array.from(words[0] ?? "").slice(0, 2);
  return letters.join("").toUpperCase();
}

/** The six shapes a cell of the mark can take, drawn in a 12 by 12 cell: circle, square, quarter circle, diamond, half circle, bar. */
const CELL = [
  "M6 1a5 5 0 1 0 0 10A5 5 0 0 0 6 1Z",
  "M1.5 1.5h9v9h-9Z",
  "M0 12V0a12 12 0 0 1 12 12Z",
  "M6 0.5 11.5 6 6 11.5 0.5 6Z",
  "M0 12a6 6 0 0 1 12 0Z",
  "M0 3h12v6H0Z",
] as const;

/** The four cells of a mark: which shape, and turned how far (in quarter turns). */
export function markOf(name: string): { shape: number; turn: number }[] {
  const hash = hashOf(name);
  return [0, 1, 2, 3].map((at) => ({ shape: ((hash >>> (at * 5)) & 31) % CELL.length, turn: (hash >>> (20 + at * 2)) & 3 }));
}

/** A small stream of numbers from one hash. */
function stream(seed: string) {
  let state = hashOf(seed) || 1;
  return (to: number): number => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return (state >>> 8) % to;
  };
}

interface Drawing {
  seed: string;
  ink: string;
}

function Cells({ seed, ink }: Drawing) {
  return markOf(seed).map((cell, at) => (
    <Path key={at} d={CELL[cell.shape] ?? CELL[0]} fill={ink} transform={`translate(${(at % 2) * 12} ${Math.floor(at / 2) * 12}) rotate(${cell.turn * 90} 6 6)`} />
  ));
}

function Rings({ seed, ink }: Drawing) {
  const next = stream(seed);
  const count = 2 + next(2);
  return (
    <>
      {Array.from({ length: count }, (_, at) => (
        <Circle key={at} cx={12 + (next(3) - 1)} cy={12 + (next(3) - 1)} r={9 - at * (8 / count)} fill="none" stroke={ink} strokeWidth={1.4 + next(2) * 0.8} />
      ))}
      <Circle cx={12} cy={12} r={2} fill={ink} />
    </>
  );
}

function Bars({ seed, ink }: Drawing) {
  const next = stream(seed);
  return [2, 7.5, 13, 18.5].map((x) => {
    const height = 6 + next(15);
    return <Rect key={x} x={x} y={22 - height} width={3.5} height={height} rx={1} fill={ink} />;
  });
}

function Dots({ seed, ink }: Drawing) {
  const next = stream(seed);
  const sizes = [0, 1, 2, 3, 4].map(() => 1.2 + next(4) * 0.8);
  const at = [4, 12, 20];
  return at.flatMap((y, row) => at.map((x, col) => <Circle key={`${row}${col}`} cx={x} cy={y} r={sizes[Math.abs(col - 1) + Math.abs(row - 1)] ?? 2} fill={ink} />));
}

function Waves({ seed, ink }: Drawing) {
  const next = stream(seed);
  return [7, 12, 17].map((y) => {
    const amp = 2 + next(3);
    return <Path key={y} d={`M2 ${y} q 5 ${-amp * 2} 10 0 t 10 0`} fill="none" stroke={ink} strokeWidth={2} strokeLinecap="round" />;
  });
}

function Tiles({ seed, ink }: Drawing) {
  const next = stream(seed);
  const grid = Array.from({ length: 5 }, () => [next(2) === 1, next(2) === 1, next(2) === 1]);
  // The left three columns are drawn; the right two mirror them, so every mark is symmetric.
  return grid.flatMap((row, y) =>
    [0, 1, 2, 3, 4].filter((x) => row[x < 3 ? x : 4 - x]).map((x) => <Rect key={`${x}-${y}`} x={2.2 + x * 3.9} y={2.2 + y * 3.9} width={3.5} height={3.5} rx={0.8} fill={ink} />),
  );
}

function Petals({ seed, ink }: Drawing) {
  const count = 5 + stream(seed)(4);
  return (
    <>
      {Array.from({ length: count }, (_, at) => (
        <Ellipse key={at} cx={12} cy={6.2} rx={2.4} ry={4.6} fill={ink} transform={`rotate(${(360 / count) * at} 12 12)`} />
      ))}
      <Circle cx={12} cy={12} r={1.8} fill={ink} />
    </>
  );
}

function Initials({ seed, ink }: Drawing) {
  return (
    <SvgText x={12} y={16.4} textAnchor="middle" fontSize={12} fontWeight="700" fill={ink}>
      {initialsOf(seed) || "?"}
    </SvgText>
  );
}

const STYLES = [Cells, Rings, Bars, Dots, Waves, Tiles, Petals, Initials] as const;

/** The generated mark of a style; a style this app does not know is drawn as the first. */
export function ArtMark({ style, seed, ink, size }: Drawing & { style: number; size: number }) {
  const Draw = STYLES[style] ?? Cells;
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" accessible={false} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
      <G>
        <Draw seed={seed.trim().toLowerCase() || "agent"} ink={ink} />
      </G>
    </Svg>
  );
}

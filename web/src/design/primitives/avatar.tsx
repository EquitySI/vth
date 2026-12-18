import type { AvatarArt } from "../contract/agents";
import { ArtMark, PictureMock, artTint } from "./avatarart";
import css from "./avatar.module.css";

// A rounded square picture of an agent or a person: their image, or a default made from the name (a small geometric
// mark drawn from a hash of the name, on a tint chosen by the same hash), and an optional status dot. The tints are
// the chart series' colours mixed into the surface, so they follow the theme; the mark is the series colour itself,
// which keeps 3:1 against its tint in both themes.

export type AvatarSize = 16 | 24 | 28 | 32 | 40 | 56 | 72;
export type AvatarStatus = "replying" | "off" | "error";

export interface AvatarProps {
  name: string;
  size?: AvatarSize | undefined;
  /** The picture's address (a file of the app or a data URI); the generated default when left out. */
  src?: string | undefined;
  status?: AvatarStatus | undefined;
  /** The name the picture is announced by; left out, it is decoration beside the name. */
  label?: string | undefined;
  /** What the owner made of the picture (UX-05 A1): one of eight generated marks with a tint or a colour, or a picture.
   * Left out, the default of the name. */
  art?: AvatarArt | undefined;
}

export const AVATAR_TINTS = 6;

/** A 32-bit number that is the same for the same name: a djb2 hash of the name without case or outer spaces. */
export function hashOf(name: string): number {
  let hash = 5381;
  for (const char of name.trim().toLowerCase()) {
    hash = (hash * 33 + (char.codePointAt(0) ?? 0)) >>> 0;
  }
  return hash;
}

/** A number from 0 to 5: which tint the name has. */
export const tintOf = (name: string): number => hashOf(name) % AVATAR_TINTS;

/** The first letter of the first two words, or the first two letters of one word. */
export function initialsOf(name: string): string {
  const words = name.trim().split(/[\s\-_./]+/).filter(Boolean);
  const letters = words.length > 1 ? words.slice(0, 2).map((word) => Array.from(word)[0] ?? "") : Array.from(words[0] ?? "").slice(0, 2);
  return letters.join("").toUpperCase();
}

/** The six shapes a cell of the mark can take, drawn in a 12 by 12 cell. */
const CELL = [
  // circle
  "M6 1a5 5 0 1 0 0 10A5 5 0 0 0 6 1Z",
  // square
  "M1.5 1.5h9v9h-9Z",
  // quarter circle, centre at the lower left
  "M0 12V0a12 12 0 0 1 12 12Z",
  // diamond
  "M6 0.5 11.5 6 6 11.5 0.5 6Z",
  // half circle, flat side down
  "M0 12a6 6 0 0 1 12 0Z",
  // bar
  "M0 3h12v6H0Z",
] as const;

/** The four cells of a mark: which shape, and turned how far (in quarter turns), taken from the hash's bits. */
export function markOf(name: string): { shape: number; turn: number }[] {
  const hash = hashOf(name);
  return [0, 1, 2, 3].map((at) => ({ shape: ((hash >>> (at * 5)) & 31) % CELL.length, turn: (hash >>> (20 + at * 2)) & 3 }));
}

export function Avatar({ name, size = 24, src, status, label, art }: AvatarProps) {
  const cells = markOf(name);
  const made = art && !src ? art : null;
  return (
    <span
      className={css.avatar}
      data-size={size}
      data-tint={src || art?.picture || art?.custom ? undefined : made ? artTint(made) : tintOf(name)}
      data-custom={made?.custom ? "" : undefined}
      data-picture={made?.picture ? "" : undefined}
      style={made?.custom ? { background: made.custom } : undefined}
      role={label ? "img" : undefined}
      aria-label={label ? `${label}${status ? `, ${status === "replying" ? "Replying" : status === "off" ? "Off" : "Error"}` : ""}` : undefined}
      aria-hidden={label ? undefined : true}
    >
      {src ? (
        <img className={css.image} src={src} alt="" />
      ) : made?.picture ? (
        <PictureMock name={made.picture.name} zoom={made.picture.zoom} x={made.picture.x} y={made.picture.y} />
      ) : made ? (
        <ArtMark style={made.style} seed={made.seed || name} />
      ) : (
        <svg className={css.mark} viewBox="0 0 24 24" focusable="false" aria-hidden="true">
          {cells.map((cell, at) => (
            <path
              key={at}
              d={CELL[cell.shape]}
              fill="currentColor"
              transform={`translate(${(at % 2) * 12} ${Math.floor(at / 2) * 12}) rotate(${cell.turn * 90} 6 6)`}
            />
          ))}
        </svg>
      )}
      {status ? <span className={css.dot} data-status={status} /> : null}
    </span>
  );
}

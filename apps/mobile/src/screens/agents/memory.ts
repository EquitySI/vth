import { own } from "../../design/i18n/own";
import { formatCount } from "../shared/format";

// How the memory and the soul of an agent read: sizes, how full it is, and the names of its notes.

const NBSP = " ";

/** The bytes of a text in UTF-8: what the limits count. */
export function utf8Length(text: string): number {
  let bytes = 0;
  for (const char of text) {
    const code = char.codePointAt(0) ?? 0;
    bytes += code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
  }
  return bytes;
}

/** `264 of 16,384 bytes`: how much of a limit a text uses. */
export function limitText(bytes: number, limit: number): string {
  return `${formatCount(bytes)}${NBSP}of${NBSP}${formatCount(limit)}${NBSP}bytes`;
}

/** 1,840 bytes; 61.4 KiB; 1.2 MiB. A number and its unit never break apart. */
export function bytesText(bytes: number): string {
  if (bytes < 10_000) {
    return `${formatCount(bytes)}${NBSP}${bytes === 1 ? "byte" : "bytes"}`;
  }
  return bytes < 1_048_576 ? `${(bytes / 1024).toFixed(1)}${NBSP}KiB` : `${(bytes / 1_048_576).toFixed(1)}${NBSP}MiB`;
}

export interface MemoryUsage {
  /** 0 to 1; a memory over its limit fills the bar. */
  value: number;
  tone: "accent" | "warning" | "danger";
  text: string;
}

/** How full the memory is: warning from 80 % of the limit, danger over it (Spec 31 section 2.8). */
export function memoryUsage(bytes: number, limit: number): MemoryUsage {
  const share = bytes / limit;
  return {
    value: Math.min(1, share),
    tone: share > 1 ? "danger" : share >= 0.8 ? "warning" : "accent",
    text: `${bytesText(bytes)} of ${bytesText(limit)} (${Math.round(share * 100)}${NBSP}%)`,
  };
}

const INDEX = "MEMORY.md";

export const isIndex = (file: string): boolean => file === INDEX;

/** A note as drawn: by its own name, without the ending of its file. */
export const noteName = (file: string): string => (isIndex(file) ? "Index" : own(file.replace(/\.md$/, "")));

/** The text of a file without the block of settings at its top. */
export const bodyOf = (text: string): string => text.replace(/^---\n[\s\S]*?\n---\n+/, "");

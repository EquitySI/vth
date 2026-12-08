import { useMemo } from "react";
import { useLocation } from "react-router-dom";

/** The query keys that name an account: they stay in the address and never go to the chat (Spec 39 section 9.8). */
const PRIVATE_KEYS = new Set(["account"]);
/** The longest address `--context-url` takes. */
const MAX_URL = 8000;

/** Percent-encodes everything but the characters `--context-url` accepts. */
const encode = (text: string) =>
  Array.from(new TextEncoder().encode(text))
    .map((b) => {
      const c = String.fromCharCode(b);
      return /[A-Za-z0-9._~-]/.test(c) ? c : `%${b.toString(16).toUpperCase().padStart(2, "0")}`;
    })
    .join("");

function decode(text: string): string | null {
  try {
    return decodeURIComponent(text);
  } catch {
    return null;
  }
}

/** Whether a query key is a private one, however often it was percent-encoded. */
function isPrivate(key: string): boolean {
  let name = key;
  for (let next = decode(name); next !== null && next !== name; next = decode(name)) name = next;
  // Control characters are removed first, so none of them hides a private key.
  return PRIVATE_KEYS.has(name.replace(/[\u0000-\u001f\u007f]/g, "").trim().toLowerCase());
}

/**
 * The value of `--context-url` for a page: the path and every query key but the private ones, in the order of
 * the address, encoded to the characters the command accepts. Null when the page cannot be named safely (a dot
 * segment) or the result is longer than the command takes.
 */
export function contextUrlOf(pathname: string, search: string): string | null {
  const segments = pathname.split("/").map(decode);
  if (segments.some((s) => s === null || s === "." || s === "..")) return null;
  const path = segments.map((s) => encode(s as string)).join("/");
  if (!path.startsWith("/") || path.includes("//")) return null;
  const query = Array.from(new URLSearchParams(search))
    .filter(([key]) => !isPrivate(key))
    .map(([key, value]) => `${encode(key)}=${encode(value)}`)
    .join("&");
  const url = query ? `${path}?${query}` : path;
  return url.length <= MAX_URL ? url : null;
}

export interface PageContext {
  /** The address of the page as shown: path and query. */
  url: string;
  /** What `--context-url` takes, or null when the page cannot be sent. */
  contextUrl: string | null;
}

/** The page the person is looking at, from the router. */
export function usePageContext(): PageContext {
  const { pathname, search } = useLocation();
  return useMemo(
    // An address too long to send goes as its path alone.
    () => ({ url: `${pathname}${search}`, contextUrl: contextUrlOf(pathname, search) ?? contextUrlOf(pathname, "") }),
    [pathname, search],
  );
}

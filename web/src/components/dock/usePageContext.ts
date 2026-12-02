import { useMemo } from "react";
import { useLocation } from "react-router-dom";

/** The query keys of a page that name an object the server can read (`run` on Studio, `session` on Paper). */
const KEPT_KEYS = ["run", "session"] as const;
const MAX_URL = 2048;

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

/**
 * The value of `--context-url` for a page: the path and the kept query keys, encoded to the characters the
 * command accepts. Null when the page cannot be named safely (a dot segment, an over-long address): the
 * dock then sends no context rather than a failing one.
 */
export function contextUrlOf(pathname: string, search: string): string | null {
  const segments = pathname.split("/").map(decode);
  if (segments.some((s) => s === null || s === "." || s === "..")) return null;
  const path = segments.map((s) => encode(s as string)).join("/");
  if (!path.startsWith("/") || path.includes("//")) return null;
  const params = new URLSearchParams(search);
  const query = KEPT_KEYS.flatMap((key) => {
    const value = params.get(key);
    return value ? [`${key}=${encode(value)}`] : [];
  }).join("&");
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
  return useMemo(() => ({ url: `${pathname}${search}`, contextUrl: contextUrlOf(pathname, search) }), [pathname, search]);
}

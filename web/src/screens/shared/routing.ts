import type { ComponentType } from "react";
import type { IconName } from "../../design/primitives";

// What a screen tells the prototype about itself: where it lives, what it is called, and the
// component that loads it from the mock API. The prototype's router and the developer's router both
// read this table; a screen never navigates by importing another screen.

export interface RouteProps {
  /** The mock API scenario of ?scenario=<name>. */
  scenario: string;
  params: Record<string, string>;
  query: URLSearchParams;
  /** Go to an address of this app: "/research/runs/r_67341871", "/live/accounts?account=binance:main". `replace` keeps
   * the history as it is: a filter or a closed dialog is not a place to go back to. */
  navigate: (address: string, options?: { replace?: boolean | undefined }) => void;
}

export interface RouteDef {
  id: string;
  /** "/research/runs/:id": a segment that starts with a colon is a parameter. */
  pattern: string;
  title: (params: Record<string, string>, query: URLSearchParams) => string;
  icon: IconName;
  /** No tablet or phone version: the app shows Open this on the PC. */
  pcOnly?: boolean;
  /** The part of the app it belongs to. The shells read the address itself (screens/workspace/places.ts). */
  destination?: "home" | "runs" | "paper" | "connectors" | "bots" | "chat" | "settings";
  Component: ComponentType<RouteProps>;
}

export interface Matched {
  route: RouteDef;
  params: Record<string, string>;
  query: URLSearchParams;
}

export function splitAddress(address: string): { path: string; query: URLSearchParams } {
  const at = address.indexOf("?");
  return at === -1
    ? { path: address, query: new URLSearchParams() }
    : { path: address.slice(0, at), query: new URLSearchParams(address.slice(at)) };
}

export function matchRoute(routes: readonly RouteDef[], address: string): Matched | null {
  const { path, query } = splitAddress(address);
  const parts = path.split("/").filter(Boolean);
  for (const route of routes) {
    const pattern = route.pattern.split("/").filter(Boolean);
    if (pattern.length !== parts.length) {
      continue;
    }
    const params: Record<string, string> = {};
    const ok = pattern.every((segment, index) => {
      const part = parts[index] ?? "";
      if (segment.startsWith(":")) {
        params[segment.slice(1)] = decodeURIComponent(part);
        return true;
      }
      return segment === part;
    });
    if (ok) {
      return { route, params, query };
    }
  }
  return null;
}

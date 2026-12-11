import type { Platform } from "../../design/primitives";
import { appRouteOf } from "../../features/alerts/links";

// Where an alert's `link` goes (Spec 30 section 14.9). `link` is the PC address of the screen that shows the object.
// The app maps it to its own route (`appRouteOf`, the one table), and a link it has no route for shows "Open this on the
// PC".

/** What the row says when the app has no route for the link. */
export const OPEN_ON_PC = "Open this on the PC";

/** The address a tap opens, or null when this platform has no screen for the link. */
export function addressOf(link: string, platform: Platform): string | null {
  if (link === "") {
    return null;
  }
  return platform === "pc" || appRouteOf(link) !== null ? link : null;
}

/** What Open does, in words, for the tooltip and the hidden text of a row. Null when it opens nothing here. */
export function opensWords(link: string, platform: Platform): string | null {
  const address = addressOf(link, platform);
  if (address === null) {
    return null;
  }
  if (address === "/") {
    return platform === "pc" ? "Opens the Overview" : "Opens Home";
  }
  if (address === "/paper") {
    return "Opens the paper session";
  }
  if (address.startsWith("/runs/")) {
    return "Opens the run";
  }
  if (address.startsWith("/connectors")) {
    return "Opens the account";
  }
  return "Opens the page";
}

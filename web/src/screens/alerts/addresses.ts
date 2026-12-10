import type { Platform } from "../../design/primitives";

// Where an alert's `link` goes (Spec 30 section 14.9). `link` is the PC address of the screen that shows the object.
// The PC opens it as a tab. The app maps it to its own route, and a link it has no route for shows "Open this on
// the PC". The screen never builds an address by itself: it asks this table, so the route layer and the tests agree.

/** What the row says when the app has no route for the link. */
export const OPEN_ON_PC = "Open this on the PC";

const ID = "[^/?#\\s]+";
// `/`, `/paper`, `/runs/<id>` and `/connectors?account=<key>`: the four the app has (Spec 30 section 14.9).
const APP_LINKS = [/^\/$/, /^\/paper$/, new RegExp(`^/runs/${ID}$`), new RegExp(`^/connectors\\?account=${ID}$`)];

/** The address a tap opens, or null when this platform has no screen for the link. */
export function addressOf(link: string, platform: Platform): string | null {
  if (link === "") {
    return null;
  }
  if (platform === "pc") {
    // An address of this app only: a link that names another place is not opened.
    return /^\/(?!\/)/.test(link) ? link : null;
  }
  return APP_LINKS.some((pattern) => pattern.test(link)) ? link : null;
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

/** The address of one alert's detail: the other pane of the PC (`/alerts?alert=al_1046`). */
export function detailAddress(id: string): string {
  return `/alerts?alert=${encodeURIComponent(id)}`;
}

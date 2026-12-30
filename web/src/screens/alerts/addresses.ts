// Where an alert's `link` goes (Spec 30 section 14.9). `link` is the address of the screen that shows the object. The screen
// never builds an address by itself: it asks this table. An alert keeps the link it was stored with, so a link of an older one
// ("/connectors?account=<key>", "/runs/<id>", "/paper") still opens: the router leads it to the page's address of today.

/** What the detail says when the link opens nothing here. */
export const OPEN_ON_PC = "Open this on the PC";

/** The address Open goes to: an address of this app only, null for a link that names another place. */
export function addressOf(link: string): string | null {
  return /^\/(?!\/)/.test(link) ? link : null;
}

/** The address of one alert's detail: the other pane (`/alerts?alert=al_1046`). */
export function detailAddress(id: string): string {
  return `/alerts?alert=${encodeURIComponent(id)}`;
}

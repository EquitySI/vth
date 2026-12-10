// The addresses of the design and the routes of the app (Spec 30 section 14.9). The design names the PC's addresses
// (`/trading`, `/alphas` as Research's first view); the app's tabs are screens of their own, and every route of today
// keeps its address, so a link, an alert or a pairing link still opens.

const TAB_ROUTE: Readonly<Record<string, string>> = { "/trading": "/live" };

const TAB_ADDRESS: Readonly<Record<string, string>> = { "/research": "/alphas", "/live": "/trading", "/menu": "/" };

/** Where an address of the design opens in the app: the PC's Live trading is the Live tab. */
export function routeOfAddress(address: string): string {
  const at = address.indexOf("?");
  const path = at === -1 ? address : address.slice(0, at);
  const query = at === -1 ? "" : address.slice(at);
  return `${TAB_ROUTE[path] ?? path}${query}`;
}

/** The design's address of an open route, so the shell can mark its tab and its view. */
export function designAddressOf(pathname: string): string {
  return TAB_ADDRESS[pathname] ?? pathname;
}

/** What the person presses to open each tab. */
export const TAB_OPEN = { home: "/", research: "/research", live: "/live", bots: "/bots" } as const;

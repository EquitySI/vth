// The addresses of the agent's page before UX-08j: `?tab=chat|instructions|activity` and `&session=` on its own. Each lands
// on the view that took its place, so no link, bookmark or page context breaks (Spec 16 section 13.2).

const TABS: Readonly<Record<string, string>> = {
  chat: "sessions",
  instructions: "profile",
  activity: "home",
};

/** The address a legacy one stands for, or null when it is current. `?session=<id>` was one chat of the agent: it opens in
 * the Sessions tab. */
export function currentAddress(id: string, query: URLSearchParams): string | null {
  const tab = query.get("tab");
  const session = query.get("session");
  const mapped = tab === null ? (session === null ? undefined : "sessions") : TABS[tab];
  if (mapped === undefined) {
    return null;
  }
  const next = new URLSearchParams(query);
  if (mapped !== "sessions") {
    next.delete("session");
  }
  if (mapped === "home") {
    next.delete("tab");
  } else {
    next.set("tab", mapped);
  }
  return `/agents/${encodeURIComponent(id)}${next.size > 0 ? `?${next.toString()}` : ""}`;
}

// The addresses of the bot workspace before the design: `?tab=chat|instructions|skills|memory|files|schedules|settings|activity`
// and `&session=`. Each lands on the view that took its place, so no link, bookmark or page context breaks (Spec 16
// section 13.2).

const TABS: Readonly<Record<string, string>> = {
  chat: "overview",
  instructions: "profile",
  settings: "profile",
  schedules: "overview",
  activity: "overview",
};

/** The address a legacy one stands for, or null when it is current. `?tab=chat&session=<id>` was one chat of the bot:
 * it opens in Chat, as the workspace's chats do. */
export function currentAddress(id: string, query: URLSearchParams): string | null {
  const tab = query.get("tab");
  const session = query.get("session");
  if (session !== null && (tab === null || tab === "chat")) {
    return `/chat?session=${encodeURIComponent(session)}`;
  }
  const mapped = tab === null ? undefined : TABS[tab];
  if (mapped === undefined && session === null) {
    return null;
  }
  const next = new URLSearchParams(query);
  next.delete("session");
  if (mapped === undefined) {
    return `/agents/${encodeURIComponent(id)}${next.size > 0 ? `?${next.toString()}` : ""}`;
  }
  if (mapped === "overview") {
    next.delete("tab");
  } else {
    next.set("tab", mapped);
  }
  return `/agents/${encodeURIComponent(id)}${next.size > 0 ? `?${next.toString()}` : ""}`;
}

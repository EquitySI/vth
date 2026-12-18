// The addresses of the agent's page before UX-08j: `?tab=overview|chat|instructions|activity` and `&session=`. Each lands
// on the view that took its place, so no link, bookmark or page context breaks (Spec 16 section 13.2). `?tab=schedules`
// and `?tab=settings` are tabs again.

const TABS: Readonly<Record<string, string>> = {
  overview: "home",
  chat: "sessions",
  instructions: "profile",
  activity: "home",
};

/** The address a legacy one stands for, or null when it is current. `?tab=chat&session=<id>` was one chat of the bot:
 * it opens in Chat, as the workspace's chats do, and so does a session asked of the Sessions tab. */
export function currentAddress(id: string, query: URLSearchParams): string | null {
  const tab = query.get("tab");
  const session = query.get("session");
  if (session !== null && (tab === null || tab === "chat" || tab === "sessions")) {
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
  if (mapped === "home") {
    next.delete("tab");
  } else {
    next.set("tab", mapped);
  }
  return `/agents/${encodeURIComponent(id)}${next.size > 0 ? `?${next.toString()}` : ""}`;
}

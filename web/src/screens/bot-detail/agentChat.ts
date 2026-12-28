// The chat of one agent, the Sessions tab of its page: the chat writes the addresses of Chat, and here they are the
// agent's own.

/** `/chat?session=...` of the chat becomes the agent's own address; any other address stays. */
export function agentChatAddress(address: string, bot: string): string {
  if (!/^\/chat(\?|$)/.test(address)) {
    return address;
  }
  const session = new URLSearchParams(address.split("?")[1] ?? "").get("session");
  return `/agents/${encodeURIComponent(bot)}?tab=sessions${session ? `&session=${encodeURIComponent(session)}` : ""}`;
}

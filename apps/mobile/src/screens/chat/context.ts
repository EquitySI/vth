/** The address of Chat, with a session open. */
export function chatAddress(session?: string | null): string {
  return session ? `/chat?session=${encodeURIComponent(session)}` : "/chat";
}

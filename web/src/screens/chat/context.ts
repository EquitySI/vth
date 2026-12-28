import { isAppAddress } from "../../design/primitives";

// The page as context, in the address (`/chat?session=…&context=…`): the open chat and the attached page are both
// read from it, so a reload and Back give the same view and any screen can send itself to a chat by linking there.

/** The address attached to a chat, or null: only a page of this app may be one. */
export function contextOf(value: string | null | undefined): string | null {
  return value && isAppAddress(value) ? value : null;
}

/** The address of Chat with a session open, a page attached and a text for the composer; each is optional. */
export function chatAddress(session?: string | null, context?: string | null, draft?: string | null): string {
  const parts = [
    session ? `session=${encodeURIComponent(session)}` : null,
    context ? `context=${encodeURIComponent(context)}` : null,
    draft ? `draft=${encodeURIComponent(draft)}` : null,
  ].filter((part) => part !== null);
  return parts.length === 0 ? "/chat" : `/chat?${parts.join("&")}`;
}

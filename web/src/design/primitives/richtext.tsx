import { MarkdownReply, openInApp, type ReplyPicture, type ReplyView } from "./markdownreply";

// An agent's reply as the app draws it (UX11-22): `MarkdownReply` does the drawing (headings, lists, a table of more
// than 8 rows cut to 8 and sortable, code with Copy, quotes, charts, links to pages of the app); this is the name the
// chat rows know it by.

export { openInApp };

export interface RichTextProps {
  text: string;
  /** Go to a page of the app that a link names. */
  onOpen?: ((address: string) => void) | undefined;
  /** Greyed: the part of a reply that was written before it stopped. */
  muted?: boolean | undefined;
  /** The pictures the text may name (`![alt](img:id)`); left out, each one says "Picture not available". */
  pictures?: readonly ReplyPicture[] | undefined;
  /** The reply drawn already opened or pointed at (the gallery). */
  view?: ReplyView | undefined;
}

export function RichText({ text, onOpen, muted, pictures, view }: RichTextProps) {
  return <MarkdownReply text={text} onOpen={onOpen} muted={muted} pictures={pictures} view={view} />;
}

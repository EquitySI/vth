import { MarkdownReply, type MarkdownReplyProps } from "./markdownreply";

// An agent's reply as the app draws it. `MarkdownReply` does the drawing; this is the name the rows of a chat know it by.

export { openInApp } from "./richparse";

export type RichTextProps = MarkdownReplyProps;

export function RichText(props: RichTextProps) {
  return <MarkdownReply {...props} />;
}

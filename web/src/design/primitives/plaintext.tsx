import { Button } from "./controls";
import css from "./plaintext.module.css";

// Text of an entry that an author wrote (a description, a changelog): drawn as plain text and nothing else. Line
// breaks are kept; markdown, HTML and links are not read, so `<script>` shows as the characters it is. A long text is
// collapsed to a few lines with Show more, and one over the limit is cut with a sentence that says so.

export interface PlainTextProps {
  /** What the text is, for screen readers and the Show more button: `Description`. */
  label: string;
  text: string;
  /** The most characters shown (the entry file's own limit: 8,000 for a description). */
  limit: number;
  /** Collapsed to this many lines until `expanded`. */
  lines?: number | undefined;
  expanded: boolean;
  onToggle: () => void;
}

/** Lines a long text is collapsed to. */
export const COLLAPSED_LINES = 8;

/** The text is long enough to need Show more. */
export function isLongText(text: string, lines = COLLAPSED_LINES): boolean {
  return text.split("\n").length > lines || text.length > lines * 90;
}

export function PlainText({ label, text, limit, lines = COLLAPSED_LINES, expanded, onToggle }: PlainTextProps) {
  const cut = text.length > limit;
  const shown = cut ? text.slice(0, limit) : text;
  const long = isLongText(shown, lines);
  return (
    <div className={css.block}>
      <div
        className={css.text}
        lang="en"
        dir="auto"
        translate="no"
        aria-label={label}
        role="group"
        data-clamped={long && !expanded ? true : undefined}
        style={long && !expanded ? { WebkitLineClamp: lines } : undefined}
      >
        {shown}
      </div>
      {cut ? <p className={css.note}>{`Shown up to ${limit.toLocaleString("en-US")} characters; the rest is cut.`}</p> : null}
      {long ? (
        <div className={css.more}>
          <Button
            variant="link"
            size="sm"
            icon={expanded ? "chevronUp" : "chevronDown"}
            label={expanded ? "Show less" : "Show more"}
            context={label}
            onPress={onToggle}
          />
          <span className={css.size}>{`${shown.length.toLocaleString("en-US")} of ${limit.toLocaleString("en-US")} characters`}</span>
        </div>
      ) : null}
    </div>
  );
}

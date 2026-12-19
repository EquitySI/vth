import { Button, Icon } from "../../../design/primitives";
import link from "./extlink.module.css";
import css from "./plaintext.module.css";

// Text an author wrote (PLG-30, the PLG-29 design): a description or a changelog is drawn as one React text node and
// nothing else, so `<script>` shows as the characters it is and no markdown, HTML or link is read. A support address
// becomes a link only when it is https; anything else stays the text it is.

export interface PlainTextProps {
  label: string;
  text: string;
  /** The most characters shown (the entry file's own limit). */
  limit: number;
  lines?: number | undefined;
  expanded: boolean;
  onToggle: () => void;
}

export const COLLAPSED_LINES = 8;

export const isLongText = (text: string, lines = COLLAPSED_LINES): boolean => text.split("\n").length > lines || text.length > lines * 90;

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
          <Button variant="link" size="sm" icon={expanded ? "chevronUp" : "chevronDown"} label={expanded ? "Show less" : "Show more"} context={label} onPress={onToggle} />
          <span className={css.size}>{`${shown.length.toLocaleString("en-US")} of ${limit.toLocaleString("en-US")} characters`}</span>
        </div>
      ) : null}
    </div>
  );
}

/** An address a link may open: https, a host and an optional path, no spaces. */
export const isHttps = (address: string): boolean => /^https:\/\/[^\s/?#]+([/?#]\S*)?$/.test(address);

export function ExtLink({ address, label }: { address: string; label: string }) {
  const shown = address.replace(/^https:\/\//, "");
  if (!isHttps(address)) {
    return (
      <span className={link.plain} translate="no" dir="ltr">
        {address}
      </span>
    );
  }
  return (
    <a className={link.link} href={address} target="_blank" rel="noopener noreferrer" aria-label={`${label}: ${shown} (opens in a new tab)`} translate="no" dir="ltr">
      <span>{shown}</span>
      <Icon name="external" size={14} />
    </a>
  );
}

/** An address shown as the text it is, never a link and never translated: the repository the catalog is read from. */
export function Address({ address }: { address: string }) {
  return (
    <span className={link.plain} translate="no" dir="ltr">
      {address}
    </span>
  );
}

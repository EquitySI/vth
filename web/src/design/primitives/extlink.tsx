import { Icon } from "./icons";
import css from "./extlink.module.css";

// A link to a page that is not this app's: the support page of an entry (PLG-29). It is plain text that opens in a new
// tab, with `rel="noopener noreferrer"`. Only an https address becomes a link: anything else (a script, a data or a
// mail address) an author might write stays as the text it is, never a link.

export interface ExtLinkProps {
  /** The address, as the entry wrote it, shown as it is (without its scheme). */
  address: string;
  /** What the link is: read before its address, and the name of the link. */
  label: string;
  /** Words shown in place of the address: the name still says where it goes. */
  text?: string | undefined;
}

/** An address a link may open: https, a host and an optional path, no spaces. */
export const isHttps = (address: string): boolean => /^https:\/\/[^\s/?#]+([/?#]\S*)?$/.test(address);

export function ExtLink({ address, label, text }: ExtLinkProps) {
  const shown = text ?? address.replace(/^https:\/\//, "");
  if (!isHttps(address)) {
    return (
      <span className={css.plain} translate="no" dir="ltr">
        {address}
      </span>
    );
  }
  return (
    <a className={css.link} href={address} target="_blank" rel="noopener noreferrer" aria-label={`${label}: ${shown} (opens in a new tab)`} translate="no" dir="ltr">
      <span>{shown}</span>
      <Icon name="external" size={14} />
    </a>
  );
}

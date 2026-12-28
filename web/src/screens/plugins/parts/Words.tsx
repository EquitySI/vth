import css from "../../../design/primitives/extlink.module.css";

// Text an author wrote (PLG-30, the PLG-29 design), but for the README (`Readme.tsx`). The design's primitives draw a
// changelog as one React text node and nothing else, so `<script>` shows as the characters it is, and make a link of a
// support address only when it is https.

export { ExtLink, isHttps, PlainText } from "../../../design/primitives";

/** An address shown as the text it is, never a link and never translated: the repository the catalog is read from. */
export function Address({ address }: { address: string }) {
  return (
    <span className={css.plain} translate="no" dir="ltr">
      {address}
    </span>
  );
}

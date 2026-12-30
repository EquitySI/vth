import { Fragment } from "react";

// The sentences of the service beside a check, or in a refusal. They are its own words and are shown as they came; for the
// translator each is cut into the parts that it writes on their own, and a part that is not in the catalog stays as it is.

/** The ends of the sentences, a "; " between two of them, and what the service puts before or after one: the code of a
 * refusal, "before the send", what a reason is of, the price a limit was checked at, and what could not be checked. */
const CUTS = /\. (?=[A-Z])|\.$|; (?=[a-z])|(?<=^before the send): |(?<=^ORDER_[A-Z]+): |(?<=^(?:price band not checked|no trusted price)): (?=(?:a|the) )| (?=at price \d)| (?=\(not applicable: )/;

/** The parts of a text, with what is between them. Joined, they are the text. */
export function reasonParts(text: string): string[] {
  return text.split(new RegExp(`(${CUTS.source})`)).filter((part) => part !== "");
}

export function Reason({ text }: { text: string }) {
  return reasonParts(text).map((part, index) => <Fragment key={index}>{part}</Fragment>);
}

import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as catalog } from "../src/i18n/vi";

// The words a screen shows that have no Vietnamese: the texts and labelled attributes under a root, less the shared terms,
// the catalog's own keys and the patterns that keep their words. Used by the tests of the strategy and run slot screens.

const NAMES = ["title", "placeholder", "alt", "data-label"];

/** Every text and labelled attribute under `root`, outside `translate=no`, scripts, the address probe and text fields. */
export function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = window.document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style, output, textarea")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMES) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${escape(term)}(?![\\p{L}\\p{N}_-])`, "giu"));
const KEPT = Object.entries(catalog)
  .filter(([key, to]) => key === to && key.includes("{}"))
  .map(([key]) => new RegExp(`^${key.split("{}").map(escape).join("[\\s\\S]+?")}$`));

/** The texts with letters left once the shared terms are taken out, that the catalog does not translate. */
export function missing(texts: readonly string[]): string[] {
  return texts
    .filter((text) => {
      const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
      return /\p{L}/u.test(rest) && translate(text, "vi") === text && !(text in catalog) && !KEPT.some((pattern) => pattern.test(text));
    })
    .sort();
}

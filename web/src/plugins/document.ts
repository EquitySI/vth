import { sha256Base64 } from "./sha256";

/** The document a plugin's iframe shows (Spec 41 sections 8.3 and 8.6, and the `srcdoc` fallback of the plan).
 *
 *  A frame with an opaque origin sends `Origin: null` with every file it loads, and a browser may refuse or the server's
 *  host and origin guard answers 403, so the plugin's own files are never loaded by the frame. The host reads them
 *  (same origin, from `/plugins-static/`), puts the scripts, styles and images into one document, and puts the same policy
 *  the server sends as a header into a `<meta>` tag: nothing but `data:` and the inline code, and `connect-src` from the
 *  manifest. The plugin has no file to ask for and no origin to ask from.
 *
 *  `connect-src` does not govern WebRTC (vth#811), so every script of the document starts with `GUARD`, which removes
 *  WebRTC from the window it runs in, and a second policy (`scriptPolicy`) allows a script only by the hash of its text.
 *  A child frame the plugin makes inherits both policies: a script runs there only when it is one of these texts, so the
 *  guard runs first in every window of the frame. The first policy still allows no script address, so a hash never lets
 *  a `<script src integrity>` request leave. */

export interface DocumentSource {
  /** Where the plugin's files are served: `/plugins-static/<name>/<version>/`. */
  base: string;
  /** The entry file, relative to `base`. */
  entry: string;
  connect: readonly string[];
  /** The query of the host address, given to the plugin as `window.vthQuery`. */
  query: string;
  text: (url: string) => Promise<string>;
  data: (url: string) => Promise<string>;
}

/** The policy of the document: the header of the server (Spec 41 section 8.3) with `self` replaced by what a document
 *  with no files can hold. */
export const policy = (connect: readonly string[]): string =>
  `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src ${
    connect.length > 0 ? connect.join(" ") : "'none'"
  }; base-uri 'none'; form-action 'none'`;

/** The first statement of every script of the frame: it deletes every WebRTC interface (`RTCPeerConnection`, its
 *  `webkit` name, `RTCDataChannel` and the rest) from the window it runs in, and throws, which stops the script, when one
 *  is still there. No code of the plugin runs before it in any window of the frame (see `scriptPolicy`). */
export const GUARD =
  '(function(g){var p=/^(webkit|moz)?RTC/,n=Object.getOwnPropertyNames(g),i;for(i=0;i<n.length;i++)if(p.test(n[i]))delete g[n[i]];' +
  'n=Object.getOwnPropertyNames(g);for(i=0;i<n.length;i++)if(p.test(n[i]))throw new Error("WebRTC is not available to a plugin")})(globalThis);\n';

/** The second policy of the document: a script runs only when the SHA-256 of its text is one of `hashes`, the texts the
 *  host wrote, each starting with `GUARD`. No `'unsafe-inline'`, so no `javascript:` address and no `on...` attribute
 *  runs either. A browser applies both policies, and the first allows no address for a script. */
export const scriptPolicy = (hashes: readonly string[]): string =>
  `script-src ${hashes.length > 0 ? hashes.map((hash) => `'sha256-${hash}'`).join(" ") : "'none'"}`;

/** The JavaScript types of a script element (HTML, "the script element"): any other type is a data block, which never
 *  runs and needs no guard. */
const JS_TYPES = new Set(
  ["", "module", "text/javascript", "application/javascript", "application/ecmascript", "application/x-ecmascript",
    "application/x-javascript", "text/ecmascript", "text/javascript1.0", "text/javascript1.1", "text/javascript1.2",
    "text/javascript1.3", "text/javascript1.4", "text/javascript1.5", "text/jscript", "text/livescript", "text/x-ecmascript",
    "text/x-javascript"],
);

/** `run` for a script that runs, `drop` for one the frame never needs (an import map or speculation rules: a list of
 *  addresses), `data` for a data block. */
function kind(script: Element): "run" | "drop" | "data" {
  const typed = script.getAttribute("type");
  const language = script.getAttribute("language");
  const type = (typed !== null ? typed : language ? `text/${language}` : "").trim().toLowerCase();
  if (type === "importmap" || type === "speculationrules") return "drop";
  return JS_TYPES.has(type) ? "run" : "data";
}

/** `reference` as a path under `base`, or null when it leaves the folder or is not a plain relative path. */
export function inside(base: string, from: string, reference: string): string | null {
  if (reference === "" || /^[a-z][a-z0-9+.-]*:/i.test(reference) || reference.startsWith("//")) return null;
  const origin = "http://plugin.invalid";
  const url = new URL(reference, new URL(from, origin + base));
  return url.origin === origin && url.pathname.startsWith(base) ? url.pathname : null;
}

const inline = (text: string, tag: string) => text.replace(new RegExp(`</(${tag})`, "gi"), "<\\/$1");

export async function buildDocument(source: DocumentSource): Promise<string> {
  const entry = source.base + source.entry;
  const doc = new DOMParser().parseFromString(await source.text(entry), "text/html");
  for (const meta of Array.from(doc.querySelectorAll("meta[http-equiv]"))) meta.remove();
  const resolve = (reference: string | null) => (reference === null ? null : inside(source.base, entry, reference));

  for (const script of Array.from(doc.querySelectorAll("script[src]"))) {
    const path = resolve(script.getAttribute("src"));
    if (path === null) {
      script.remove();
      continue;
    }
    const code = await source.text(path);
    script.removeAttribute("src");
    script.textContent = inline(code, "script");
  }
  for (const link of Array.from(doc.querySelectorAll("link[href]"))) {
    const rel = (link.getAttribute("rel") ?? "").toLowerCase().split(/\s+/);
    const path = resolve(link.getAttribute("href"));
    if (!rel.includes("stylesheet") || path === null) {
      link.remove();
      continue;
    }
    const style = doc.createElement("style");
    const media = link.getAttribute("media");
    if (media) style.setAttribute("media", media);
    style.textContent = inline(await source.text(path), "style");
    link.replaceWith(style);
  }
  for (const image of Array.from(doc.querySelectorAll("img[src]"))) {
    const reference = image.getAttribute("src") ?? "";
    if (reference.startsWith("data:")) continue;
    const path = resolve(reference);
    if (path === null) image.removeAttribute("src");
    else image.setAttribute("src", await source.data(path));
  }

  for (const script of Array.from(doc.querySelectorAll("script"))) {
    const found = kind(script);
    if (found === "drop") script.remove();
    else if (found === "run") script.textContent = GUARD + (script.textContent ?? "");
  }

  const head = doc.head ?? doc.documentElement.insertBefore(doc.createElement("head"), doc.body);
  const meta = doc.createElement("meta");
  meta.setAttribute("http-equiv", "Content-Security-Policy");
  meta.setAttribute("content", policy(source.connect));
  const scripts = doc.createElement("meta");
  scripts.setAttribute("http-equiv", "Content-Security-Policy");
  // Firefox resolves the host of every `<a href>` and `<link rel=dns-prefetch>` in a document unless the document turns DNS
  // prefetch off, and a later "on" does not turn it back (Spec 41 section 8.6, PLG-44). Chromium ignores it in this frame.
  const prefetch = doc.createElement("meta");
  prefetch.setAttribute("http-equiv", "x-dns-prefetch-control");
  prefetch.setAttribute("content", "off");
  const query = doc.createElement("script");
  // `<` is escaped, so a query can never close the script.
  query.textContent = `${GUARD}window.vthQuery=${JSON.stringify(source.query).replace(/</g, "\\u003c")};`;
  head.prepend(meta, scripts, prefetch, query);
  // The hashes are of the scripts as the frame will parse them: the text is read back from the document itself, so what
  // the parser makes of it is what is hashed, and a script whose text does not start with the guard gets no hash.
  const parsed = new DOMParser().parseFromString(`<!doctype html>${doc.documentElement.outerHTML}`, "text/html");
  const hashes = new Set<string>();
  for (const script of Array.from(parsed.querySelectorAll("script"))) {
    const text = script.textContent ?? "";
    if (text.startsWith(GUARD)) hashes.add(sha256Base64(text));
  }
  scripts.setAttribute("content", scriptPolicy([...hashes]));
  return `<!doctype html>${doc.documentElement.outerHTML}`;
}

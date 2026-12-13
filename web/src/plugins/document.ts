/** The document a plugin's iframe shows (Spec 41 section 8.3, and the `srcdoc` fallback of the plan).
 *
 *  A frame with an opaque origin sends `Origin: null` with every file it loads, and a browser may refuse or the server's
 *  host and origin guard answers 403, so the plugin's own files are never loaded by the frame. The host reads them
 *  (same origin, from `/plugins-static/`), puts the scripts, styles and images into one document, and puts the same policy
 *  the server sends as a header into a `<meta>` tag: nothing but `data:` and the inline code, and `connect-src` from the
 *  manifest. The plugin has no file to ask for and no origin to ask from. */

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

  const head = doc.head ?? doc.documentElement.insertBefore(doc.createElement("head"), doc.body);
  const meta = doc.createElement("meta");
  meta.setAttribute("http-equiv", "Content-Security-Policy");
  meta.setAttribute("content", policy(source.connect));
  const query = doc.createElement("script");
  // `<` is escaped, so a query can never close the script.
  query.textContent = `window.vthQuery=${JSON.stringify(source.query).replace(/</g, "\\u003c")};`;
  head.prepend(meta, query);
  return `<!doctype html>${doc.documentElement.outerHTML}`;
}

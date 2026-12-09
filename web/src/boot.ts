// The first load (Spec 16 section 17.6, D-135): `index.html` draws the shape of the shell before any script or stylesheet has
// arrived, the build turns the built `<link rel="stylesheet">` into a preload, and the app's script turns it back into a
// stylesheet, waits for it and then draws. A stylesheet that fails never settles: the placeholder of `index.html` says the
// app did not load.

/** What the placeholder says, in the kept language. `index.html` carries the same words in its own script; a test fails
 * when they differ. */
export const BOOT_WORDS = {
  en: {
    loading: "Loading",
    slow: "Still loading. The connection is slow.",
    failed: "The app did not load. Check the connection, then reload.",
    reload: "Reload",
  },
  vi: {
    loading: "Đang tải",
    slow: "Vẫn đang tải. Đường truyền chậm.",
    failed: "Ứng dụng không tải được. Hãy kiểm tra kết nối rồi tải lại.",
    reload: "Tải lại",
  },
} as const;

/** The link the build made of the stylesheet: a preload that the script turns into a stylesheet. */
export const stylesheetLink = (): HTMLLinkElement | null => document.querySelector<HTMLLinkElement>("link[data-app-css]");

/** Resolves when the stylesheet of the built page has loaded, so the first frame of the app is styled. It makes the
 * preload a stylesheet (the file is already on its way) and never resolves when the file cannot be loaded. A page with no
 * such link (the dev server, which brings its styles with the script) resolves at once. */
export function stylesheetReady(link: HTMLLinkElement | null = stylesheetLink()): Promise<void> {
  if (link === null || (link.rel === "stylesheet" && link.sheet !== null)) {
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    link.addEventListener("load", () => resolve(), { once: true });
    link.rel = "stylesheet";
    if (link.sheet !== null) {
      resolve();
    }
  });
}

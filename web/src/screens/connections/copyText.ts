/** Puts `text` on the system clipboard. A page served without TLS from another machine has no clipboard API, so the old
 * way is the fallback. A refusal is not an error of the screen: nothing is thrown. */
export function copyText(text: string): void {
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(text).catch(() => undefined);
    return;
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  try {
    document.execCommand("copy");
  } catch {
    // No clipboard: the person copies the text from the screen.
  }
  area.remove();
}

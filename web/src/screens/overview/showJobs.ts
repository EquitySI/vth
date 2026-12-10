/** Show the jobs list of the top bar. The list belongs to the workspace shell, which opens it from Ctrl+J (Spec 16
 * section 14.8); a screen asks for it the same way. */
export function showJobs(): void {
  window.dispatchEvent(new KeyboardEvent("keydown", { key: "j", code: "KeyJ", ctrlKey: true, bubbles: true, cancelable: true }));
}

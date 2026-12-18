// A page asks the Agent Dock to open on an agent with a draft in its composer (the Skills tab's "Ask now"): the person
// reads the prompt and presses Send. One window event, so a screen needs no handle on the shell.

const EVENT = "vt-dock-ask";

export interface DockAsk {
  bot: string;
  draft: string;
}

export function askInDock(ask: DockAsk): void {
  window.dispatchEvent(new CustomEvent<DockAsk>(EVENT, { detail: ask }));
}

export function onDockAsk(handler: (ask: DockAsk) => void): () => void {
  const listener = (event: Event) => {
    const detail = (event as CustomEvent<DockAsk>).detail;
    if (detail && typeof detail.bot === "string" && typeof detail.draft === "string") {
      handler(detail);
    }
  };
  window.addEventListener(EVENT, listener);
  return () => window.removeEventListener(EVENT, listener);
}

// A page renewed the Home of an agent: the Agent Dock beside it reads again when it shows that Home. One window event, so
// a screen needs no handle on the shell. It names the agent and nothing else: the new Home is what the PC answers.

const EVENT = "vt-home-renewed";

export function homeRenewed(bot: string): void {
  window.dispatchEvent(new CustomEvent<string>(EVENT, { detail: bot }));
}

export function onHomeRenewed(handler: (bot: string) => void): () => void {
  const listener = (event: Event) => {
    const bot = (event as CustomEvent<unknown>).detail;
    if (typeof bot === "string") {
      handler(bot);
    }
  };
  window.addEventListener(EVENT, listener);
  return () => window.removeEventListener(EVENT, listener);
}

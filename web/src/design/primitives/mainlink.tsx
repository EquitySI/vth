import { createContext, useContext, type ReactNode } from "react";

// What a page can do while its main does not answer (UX-10 W4): nothing. The workspace sets the reason once for the
// page under it; an action button (primary, danger, or one marked `needsMain`) is then off, keeps its place and says
// the reason when pointed at or focused. It also says whether this window is a remote of the main: a control the main
// refuses from a remote (`mainOnly`) is not drawn there.

interface MainLinkValue {
  /** Why actions are off, or null while the main answers. */
  why: string | null;
  /** This window is a remote of the main (a laptop's browser, a desktop app paired with it). */
  remote: boolean;
}

const MainLinkContext = createContext<MainLinkValue>({ why: null, remote: false });

export interface MainLinkProviderProps {
  why: string | null;
  remote?: boolean | undefined;
  children: ReactNode;
}

export function MainLinkProvider({ why, remote = false, children }: MainLinkProviderProps) {
  return <MainLinkContext.Provider value={{ why, remote }}>{children}</MainLinkContext.Provider>;
}

/** Why actions are off on this page, or null when the main answers. */
export function useMainBlocked(): string | null {
  return useContext(MainLinkContext).why;
}

/** Whether this window is a remote of the main: the controls the main refuses from one are hidden. */
export function useOnRemote(): boolean {
  return useContext(MainLinkContext).remote;
}

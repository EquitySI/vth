import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

// What the system menu says of an update (Spec 30 section 6.10): the app asks nobody in the background, so it knows of
// a newer release only after the person checked in Settings. Settings reports what it found; the menu names it.

export interface UpdateNotice {
  /** The newer version of the PC or of this app that a check found; null when none is known. */
  latest: string | null;
  report: (latest: string | null) => void;
}

const NONE: UpdateNotice = { latest: null, report: () => undefined };

const UpdateNoticeContext = createContext<UpdateNotice>(NONE);

export function UpdateNoticeProvider({ children }: { children: ReactNode }) {
  const [latest, setLatest] = useState<string | null>(null);
  const value = useMemo<UpdateNotice>(() => ({ latest, report: setLatest }), [latest]);
  return <UpdateNoticeContext.Provider value={value}>{children}</UpdateNoticeContext.Provider>;
}

export function useUpdateNotice(): UpdateNotice {
  return useContext(UpdateNoticeContext);
}

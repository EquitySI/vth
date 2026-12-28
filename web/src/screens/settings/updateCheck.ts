/** The check for a newer release, for the desktop app (its updater) and the browser (`vth update check` on the server).
 *  The shell asks once per page load and marks the System menu; Settings shows the answer, asks again and installs. */
import { useQuery } from "@tanstack/react-query";
import { type InstallMode, updateCheck } from "../../api/commands";
import { appCheckUpdate, isDesktop } from "../../api/desktop";

export interface UpdateInfo {
  current: string;
  latest: string | null;
  available: boolean;
  notes: string;
  published: string | null;
  url: string | null;
  /** `desktop` installs with the app's updater; the others come from `vth update check`. */
  mode: "desktop" | InstallMode;
}

export const UPDATE_KEY = ["update-check"] as const;

export async function checkForUpdate(force: boolean): Promise<UpdateInfo> {
  if (isDesktop()) {
    const s = await appCheckUpdate();
    return {
      current: s.current_version, latest: s.version, available: s.available, notes: s.body ?? "",
      published: s.date, url: null, mode: "desktop",
    };
  }
  const s = await updateCheck(force);
  return {
    current: s.current_version, latest: s.latest_version, available: s.update_available, notes: s.notes ?? "",
    published: s.published_at, url: s.release_url, mode: s.install_mode,
  };
}

/** One check per session; Settings asks again. */
export const useUpdateCheck = () =>
  useQuery({ queryKey: UPDATE_KEY, queryFn: () => checkForUpdate(false), staleTime: Infinity, retry: false, refetchOnWindowFocus: false });

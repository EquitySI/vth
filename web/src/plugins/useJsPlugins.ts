import { useQuery } from "@tanstack/react-query";
import { listJsPlugins, type JsPluginItem } from "../api/plugins";

export const jsPluginKeys = { list: ["js-plugins"] as const };

/** The installed JS plugins (`vt.plugins.js.list.v1`). Read when a page or the sidebar mounts and after a Refresh,
 *  and about once a minute: a JS plugin installed in a terminal needs no restart (Spec 41 section 8.2). */
export function useJsPlugins() {
  return useQuery<JsPluginItem[]>({
    queryKey: jsPluginKeys.list,
    queryFn: listJsPlugins,
    retry: false,
    refetchOnWindowFocus: false,
    staleTime: 15_000,
    refetchInterval: 60_000,
  });
}

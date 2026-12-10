import { useReducer } from "react";
import type { PluginsApi, PluginsView as PluginsData } from "../../design/contract/plugins";
import { useResource } from "../shared/resource";
import { PluginsView } from "./PluginsView";
import { fingerprintOf, initialPluginsUi, isEmptyPlugins, pluginsUi } from "./plugins";

// S-27: Plugins. Reads `plugins list` on load and on Refresh, and nothing else: a plugin is changed with a
// command a person types in a terminal (D-101). A refresh that finds a different set of packages says that a
// restart loads the change.

export interface PluginsProps {
  api: PluginsApi;
  /** The mock clock, as an ISO time. */
  now: () => string;
  /** Put text on the clipboard. The app does it; a screen never touches the browser. */
  copy: (text: string) => void;
}

export function Plugins({ api, now, copy }: PluginsProps) {
  const [ui, dispatch] = useReducer(pluginsUi, initialPluginsUi);
  const resource = useResource<PluginsData>(
    async (signal) => {
      const view = await api.list(signal);
      if (!signal.aborted) {
        dispatch({ type: "read", fingerprint: fingerprintOf(view) });
      }
      return view;
    },
    { now, isEmpty: isEmptyPlugins },
  );
  return (
    <PluginsView
      state={resource.state}
      ui={ui}
      onRefresh={resource.refresh}
      onRetry={resource.retry}
      onCopy={(id, text) => {
        copy(text);
        dispatch({ type: "copied", id });
      }}
      onDismissRestart={() => dispatch({ type: "dismiss-restart" })}
    />
  );
}

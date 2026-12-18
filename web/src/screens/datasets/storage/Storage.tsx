import { useReducer, useState } from "react";
import type { DataSettingsView } from "../../../design/contract/settings";
import { toErrorView, useResource } from "../../shared/resource";
import { changeOf, dataReducer, initialDataUi, keyOfOption, type Box } from "../../settings/data";
import { StoragePanel, type StorageActions } from "./StoragePanel";

// The container of the Storage panel (S-38): reads `data cache status` and `config show` while the panel is open, and
// saves the budget and the limits of the SQL box (`data cache set`) or clears the cache (`data cache clear`).

/** `data cache status` is read this often while the panel is open. */
export const STORAGE_REFRESH_MS = 10_000;

export interface StorageApi {
  dataSettings: () => Promise<DataSettingsView>;
  setDataSettings: (change: Partial<Record<keyof DataSettingsView["settings"], number>>) => Promise<DataSettingsView>;
  clearDataCache: () => Promise<DataSettingsView>;
}

export interface StorageProps {
  api: StorageApi;
  now: () => string;
  onClose: () => void;
}

export function Storage({ api, now, onClose }: StorageProps) {
  const [ui, dispatch] = useReducer(dataReducer, initialDataUi);
  /** The question before Clear is open. */
  const [asking, setAsking] = useState(false);
  const cache = useResource<DataSettingsView>(() => api.dataSettings(), { now, refreshMs: STORAGE_REFRESH_MS });

  const save = (box: Box) => {
    const change = cache.state.data ? changeOf(ui, cache.state.data, box) : null;
    if (!change) {
      return;
    }
    dispatch({ type: "data-saving", box });
    return api.setDataSettings(change).then(
      (view) => {
        cache.patch(() => view);
        dispatch({ type: "data-saved", box });
      },
      (error: unknown) => {
        const { message, problems } = toErrorView(error);
        // A refused value is said under its field; anything else under the Save that failed.
        const key = keyOfOption(problems[0]?.field ?? "");
        dispatch(key ? { type: "data-refused", box, key, message } : { type: "data-save-failed", box, message });
      },
    );
  };

  const clear = () => {
    setAsking(false);
    dispatch({ type: "data-clearing" });
    return api.clearDataCache().then(
      (view) => {
        cache.patch(() => view);
        dispatch({ type: "data-cleared" });
      },
      (error: unknown) => dispatch({ type: "data-clear-failed", message: toErrorView(error).message }),
    );
  };

  const actions: StorageActions = {
    onType: (key, text) => dispatch({ type: "data-type", key, text }),
    onSave: save,
    onRetry: cache.retry,
    onAskClear: () => setAsking(true),
    onCancelClear: () => setAsking(false),
    onClear: clear,
    onClose,
  };

  return <StoragePanel state={cache.state} ui={{ ...ui, asking }} actions={actions} />;
}

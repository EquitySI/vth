import { useReducer, useState } from "react";
import type { PaperApi, PaperView } from "../../design/contract/paper";
import { useAddressSync } from "../shared/addressSync";
import { toErrorView, useResource } from "../shared/resource";
import { diffFresh, NO_FRESH, type Fresh } from "./format";
import { PaperSessionView } from "./PaperSessionView";
import { useDevice } from "../../design/primitives";
import { APP_ROWS_PAGE, initialPaperUi, paperAddressOf, paperReducer, paperTabOf, queryOf, ROWS_PAGE, type PaperTab } from "./screen";

// The container of S-17: loads the status, polls it, and sends the controls once they are confirmed.
// It gets the API and the clock as props, so the screen never imports a mock.

export interface PaperProps {
  api: PaperApi;
  now: () => string;
  navigate: (address: string) => void;
  /** How often the status is read: every 5 s on the PC, every 3 s on the app (Spec 16 section 18.17). */
  pollMs?: number;
  /** The table the address asks for; left out where there is no address bar. */
  tab?: PaperTab | undefined;
}

export function Paper({ api, now, navigate, pollMs = 5000, tab }: PaperProps) {
  const { platform } = useDevice();
  const [ui, dispatch] = useReducer(paperReducer, undefined, () => initialPaperUi(platform === "app" ? APP_ROWS_PAGE : ROWS_PAGE, tab));
  const resource = useResource((signal) => api.view(queryOf(ui), signal), {
    now,
    isEmpty: (view: PaperView) => view.status.session === null,
    refreshMs: pollMs,
  });
  const [seen, setSeen] = useState<{ view: PaperView | null; fresh: Fresh }>({ view: null, fresh: NO_FRESH });
  const data = resource.state.data;
  if (data !== null && data !== seen.view && !resource.state.stale) {
    setSeen({ view: data, fresh: diffFresh(seen.view, data) });
  }

  const openTab = (next: PaperTab) => {
    dispatch({ type: "tab", tab: next });
    resource.refresh();
  };
  useAddressSync(paperAddressOf(ui.tab), tab === undefined ? undefined : paperAddressOf(tab), navigate, (address) =>
    openTab(paperTabOf(new URLSearchParams(address.split("?")[1]))),
  );

  const send = () => {
    const control = ui.confirming;
    if (!control) {
      return;
    }
    dispatch({ type: "send" });
    api.control(control, queryOf(ui)).then(
      (view) => {
        resource.patch(() => view);
        dispatch({ type: "sent" });
      },
      (error: unknown) => dispatch({ type: "failed", error: toErrorView(error) }),
    );
  };

  return (
    <PaperSessionView
      state={resource.state}
      ui={ui}
      fresh={seen.fresh}
      onRetry={resource.retry}
      onTab={openTab}
      onMoreRows={() => {
        dispatch({ type: "moreRows" });
        resource.refresh();
      }}
      onMoreEvents={() => dispatch({ type: "moreEvents" })}
      onAsk={(control) => dispatch({ type: "ask", control })}
      onCancel={() => dispatch({ type: "cancel" })}
      onConfirm={send}
      onOpen={navigate}
    />
  );
}

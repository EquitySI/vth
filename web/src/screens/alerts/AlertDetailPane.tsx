import type { Alert, AlertsApi } from "../../design/contract/alerts";
import { useResource } from "../shared/resource";
import { addressOf } from "./addresses";
import { AlertDetailView } from "./AlertDetailView";

// The container of the other pane: loads the alert the list selected (the list is the PC's only source, there is no
// call for one alert) and opens its link. An alert the PC no longer holds is "gone", never a blank pane. The route
// gives it `key={id}`, so another selection loads again.

export interface AlertDetailPaneProps {
  api: AlertsApi;
  now: () => string;
  id: string;
  onNavigate: (address: string) => void;
}

/** The most the PC lists in one answer (Spec 30 section 14.6): the detail looks for its alert in them. */
const LOOKUP_LIMIT = 200;

export function AlertDetailPane({ api, now, id, onNavigate }: AlertDetailPaneProps) {
  const resource = useResource<Alert | null>(
    (signal) => api.list({ unread: false, limit: LOOKUP_LIMIT }, signal).then((list) => list.items.find((alert) => alert.id === id) ?? null),
    { now, isEmpty: (alert) => alert === null },
  );
  return (
    <AlertDetailView
      state={resource.state}
      onRetry={resource.retry}
      onOpen={(alert) => {
        const address = addressOf(alert.link, "pc");
        // Opening reads it; a refusal or a gone alert changes nothing here, the list shows it on its next refresh.
        void api.read(alert.id, { through: false }).catch(() => undefined);
        if (address) {
          onNavigate(address);
        }
      }}
    />
  );
}

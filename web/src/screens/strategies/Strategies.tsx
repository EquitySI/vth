import { useRef, useState } from "react";
import type { ListedView, StrategiesClient } from "../strategy-shared/client";
import { widerPeriod, withPeriod } from "../../design/primitives/period";
import { useAddressSync } from "../shared/addressSync";
import { useResource } from "../shared/resource";
import { changedRows, listAddressOf, listPlaceOf, type ListPlace, type RowMark } from "./model";
import { StrategiesView } from "./StrategiesView";

// S-39 as a container: `strategies list --since --until` over the period of the address, read again every 30 s while the
// page is open. The route draws it again under a new key when the period changes.

export const REFRESH_MS = 30_000;

export interface StrategiesProps {
  api: StrategiesClient;
  now: () => string;
  query: URLSearchParams;
  /** `replace` for a filter: it is not a place to go back to. */
  navigate: (address: string, options?: { replace?: boolean | undefined }) => void;
  refreshMs?: number | undefined;
}

export function Strategies({ api, now, query, navigate, refreshMs = REFRESH_MS }: StrategiesProps) {
  const [place, setPlace] = useState<ListPlace>(() => listPlaceOf(query));
  const [fresh, setFresh] = useState<Record<string, RowMark>>({});
  const seen = useRef<ListedView | null>(null);
  const period = place.period;
  const resource = useResource<ListedView>(
    (signal) =>
      api.list(signal, period).then((view) => {
        const before = seen.current;
        if (!signal.aborted) {
          seen.current = view;
          if (before) {
            setFresh((marks) => ({ ...marks, ...changedRows(before.items, view.items) }));
          }
        }
        return view;
      }),
    { now, isEmpty: (view) => view.items.length === 0, refreshMs },
  );

  useAddressSync(
    listAddressOf(place),
    listAddressOf(listPlaceOf(query)),
    (address) => navigate(address, { replace: true }),
    (address) => setPlace(listPlaceOf(new URLSearchParams(address.split("?")[1] ?? ""))),
  );

  // A new search, sort, filter or size starts at the first page; a page change keeps the rest.
  const change = (next: Partial<ListPlace>) => setPlace((current) => ({ ...current, page: 1, ...next }));

  return (
    <StrategiesView
      state={resource.state}
      place={place}
      fresh={fresh}
      onSearch={(q) => change({ q })}
      onSort={(sort) => change({ sort })}
      onFlag={(flag) => change({ flag })}
      onPage={(page) => change({ page })}
      onPageSize={(size) => change({ size })}
      onRetry={resource.retry}
      onWiden={() => {
        const wider = widerPeriod(place.period, Date.parse(now()));
        if (wider) {
          navigate(withPeriod(listAddressOf(place), wider, ["page"]));
        }
      }}
      onNavigate={(address) => navigate(address)}
    />
  );
}

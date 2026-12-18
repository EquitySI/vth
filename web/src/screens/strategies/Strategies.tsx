import { useRef, useState } from "react";
import type { StrategiesClient } from "../strategy-shared/client";
import type { StrategiesView as StrategiesContent } from "../../design/contract/strategies";
import { useAddressSync } from "../shared/addressSync";
import { useResource } from "../shared/resource";
import { changedRows, listAddressOf, listPlaceOf, type ListPlace, type RowMark } from "./model";
import { PAGE, StrategiesView, type StrategiesViewProps } from "./StrategiesView";

// S-39 as a container: `strategies list`, read again every 30 s while the page is open.

export const REFRESH_MS = 30_000;

export interface StrategiesProps {
  api: StrategiesClient;
  now: () => string;
  query: URLSearchParams;
  /** `replace` for a filter: it is not a place to go back to. */
  navigate: (address: string, options?: { replace?: boolean | undefined }) => void;
  refreshMs?: number | undefined;
  /** The period of the address (Research's period filter), drawn in the header. */
  periodFilter?: StrategiesViewProps["periodFilter"];
}

export function Strategies({ api, now, query, navigate, refreshMs = REFRESH_MS, periodFilter }: StrategiesProps) {
  const [place, setPlace] = useState<ListPlace>(() => listPlaceOf(query));
  const [limit, setLimit] = useState(PAGE);
  const [fresh, setFresh] = useState<Record<string, RowMark>>({});
  const seen = useRef<StrategiesContent | null>(null);
  const resource = useResource<StrategiesContent>(
    (signal) =>
      api.list(signal).then((view) => {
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

  const change = (next: Partial<ListPlace>) => {
    setPlace((current) => ({ ...current, ...next }));
    setLimit(PAGE);
  };

  return (
    <StrategiesView
      state={resource.state}
      periodFilter={periodFilter}
      place={place}
      fresh={fresh}
      limit={limit}
      onSearch={(q) => change({ q })}
      onSort={(sort) => change({ sort })}
      onMore={() => setLimit(limit + PAGE)}
      onRetry={resource.retry}
      onNavigate={(address) => navigate(address)}
    />
  );
}

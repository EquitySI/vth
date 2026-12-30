import { useEffect, useState } from "react";
import type { ErrorView } from "../../design/contract/common";
import type { Instrument, OrdersApi } from "../../design/contract/orders";
import { toErrorView } from "../shared/resource";

// The symbol search of the Order ticket (Spec 16 section 18.20). Every search ends: with the instruments, with an error
// and "Try again", or because the venue has no list. The form needs none of them: a typed symbol goes to the dry run.

/** The answer of a venue that has no list to search. */
const NO_LIST = "CONNECTOR_CONFIG";

export type SymbolSearch =
  | { phase: "idle" | "searching" | "no-list" }
  | { phase: "found"; items: Instrument[] }
  | { phase: "failed"; error: ErrorView };

type Answer = { query: string } & Extract<SymbolSearch, { phase: "found" | "failed" }>;

export function useSymbols(api: Pick<OrdersApi, "instruments">, accountKey: string, query: string): { search: SymbolSearch; retry: () => void } {
  const [answer, setAnswer] = useState<Answer | null>(null);
  /** The venue has no list: it is not asked again while the ticket is open. */
  const [noList, setNoList] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (query === "" || noList) {
      return undefined;
    }
    const controller = new AbortController();
    /** The answer to an older text is not the answer to this one. */
    const settle = (next: () => void) => {
      if (!controller.signal.aborted) {
        next();
      }
    };
    api.instruments(accountKey, query, controller.signal).then(
      (items) => settle(() => setAnswer({ query, phase: "found", items })),
      (cause: unknown) =>
        settle(() => {
          const error = toErrorView(cause);
          if (error.code === NO_LIST) {
            setNoList(true);
          } else {
            setAnswer({ query, phase: "failed", error });
          }
        }),
    );
    return () => controller.abort();
  }, [api, accountKey, query, noList, attempt]);

  const search: SymbolSearch = noList ? { phase: "no-list" } : query === "" ? { phase: "idle" } : answer?.query === query ? answer : { phase: "searching" };
  return {
    search,
    retry: () => {
      setAnswer(null);
      setAttempt((count) => count + 1);
    },
  };
}

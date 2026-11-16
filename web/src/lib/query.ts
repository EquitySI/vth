import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";

/** The address is the state of a list: a filtered view is a link. `set` writes only what changed. */
export function useQs() {
  const [params, setParams] = useSearchParams();
  const set = useCallback(
    (patch: Record<string, string | null>) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, v] of Object.entries(patch)) {
            if (v == null || v === "") next.delete(k);
            else next.set(k, v);
          }
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  const list = (key: string): string[] => (params.get(key) ?? "").split(",").filter(Boolean);
  return { params, get: (k: string) => params.get(k) ?? "", list, set };
}

import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

// A view's state in its address (Spec 16 section 13.2): the filters, the sort, the page and the period live in the query
// string, so reload, Back, Forward and a copied link bring the same view. A value at its default is left out of the
// address, so the plain address of a view is the one with its defaults.

export type AddressValue = string | number | boolean | string[];

const read = (text: string | null, fallback: AddressValue): AddressValue => {
  if (text === null) {
    return fallback;
  }
  if (typeof fallback === "number") {
    const value = Number(text);
    return text.trim() !== "" && Number.isFinite(value) ? value : fallback;
  }
  if (typeof fallback === "boolean") {
    return text === "1" || text === "true";
  }
  if (Array.isArray(fallback)) {
    return text === "" ? [] : text.split(",");
  }
  return text;
};

const same = (a: AddressValue, b: AddressValue): boolean => (Array.isArray(a) && Array.isArray(b) ? a.join(",") === b.join(",") : a === b);

const written = (value: AddressValue): string => (typeof value === "boolean" ? (value ? "1" : "0") : Array.isArray(value) ? value.join(",") : String(value));

export interface AddressChange {
  /** Change the address in place, with no new history entry: a search typed letter by letter. */
  replace?: boolean;
}

/** The state of a view as the address has it, and how to change it. `defaults` names the keys and their types. A key
 * the view does not name is left as it is. */
export function useAddressState<T extends Record<string, AddressValue>>(
  defaults: T,
): [T, (change: Partial<T> | ((state: T) => Partial<T>), options?: AddressChange) => void] {
  const [params, setParams] = useSearchParams();
  const key = JSON.stringify(defaults);
  const state = useMemo(
    () => Object.fromEntries(Object.entries(defaults).map(([name, fallback]) => [name, read(params.get(name), fallback)])) as T,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [params, key],
  );
  const set = useCallback(
    (change: Partial<T> | ((state: T) => Partial<T>), options: AddressChange = {}) => {
      const next = new URLSearchParams(params);
      const patch = typeof change === "function" ? change(state) : change;
      for (const [name, value] of Object.entries(patch) as [string, AddressValue | undefined][]) {
        const fallback = defaults[name];
        if (value === undefined || fallback === undefined || same(value, fallback)) {
          next.delete(name);
        } else {
          next.set(name, written(value));
        }
      }
      setParams(next, { replace: options.replace ?? false });
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [params, state, key, setParams],
  );
  return [state, set];
}

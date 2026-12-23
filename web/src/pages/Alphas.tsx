import { useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { UpdatingMark, useDevice } from "../design/primitives";
import { createPoolApi } from "../screens/alpha-pool/client";
import { createAlphasApi, createUniverseApi } from "../screens/alphas/client";
import { alphasPlaceOf } from "../screens/alphas/address";
import { Alphas as AlphasScreen } from "../screens/alphas/Alphas";
import { appAddress, pathOf, queryOf } from "../screens/runs/links";
import { NowProvider } from "../screens/shared/clock";

/** Where the pool is remembered for the next visit, as built. */
const KEY = "vt-pool";

/** The time "ago" is measured against: it moves on every minute while the library is open. */
function useMinute(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

const nowIso = () => new Date().toISOString();

function remembered(): string {
  try {
    return localStorage.getItem(KEY) ?? "";
  } catch {
    return "";
  }
}

function remember(pool: string): void {
  try {
    localStorage.setItem(KEY, pool);
  } catch {
    /* no storage: the pool lives in the address alone */
  }
}

/** The address the design writes names the open alpha `alpha`; this app has always called it `open`. */
const placeParams = (params: URLSearchParams): URLSearchParams => {
  const next = new URLSearchParams(params);
  const open = next.get("open");
  if (open !== null) {
    next.delete("open");
    next.set("alpha", open);
  }
  return next;
};

/** Alphas (S-04 to S-06, `/research/alphas`): the design's library over `alphas library`, the detail of the alpha in `?open=` as
 * the pane of a tablet (a PC goes to the alpha's own page), and the pool of the alphas in `?pool=` under `?view=pool`. The search, the sort, the view, the ticks and the open
 * alpha live in the address, so reload, Back and a copied link bring the same view; `?tab=pool` of the earlier pages lands
 * on `?view=pool`. */
export function Alphas() {
  const api = useMemo(() => createAlphasApi(), []);
  const poolApi = useMemo(() => createPoolApi(), []);
  const universe = useMemo(() => createUniverseApi(), []);
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const minute = useMinute();
  const { platform } = useDevice();
  const opened = params.get("open") ?? params.get("alpha");
  const fromTab = params.get("tab");
  const noPool = params.get("pool") === null;

  // The pool of the last visit comes back when the address names none.
  useEffect(() => {
    const saved = remembered();
    if (noPool && fromTab === null && saved !== "") {
      const next = new URLSearchParams(params);
      next.set("pool", saved);
      navigate({ pathname: "/research/alphas", search: `?${next.toString().replaceAll("%2C", ",")}` }, { replace: true });
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const onNavigate = useCallback(
    (to: string) => {
      if (pathOf(to) === "/research/alphas") {
        const query = queryOf(to);
        remember(query.get("pool") ?? "");
        const open = query.get("alpha");
        if (open !== null) {
          query.delete("alpha");
          query.set("open", open);
        }
        // A list stays comma-separated in the address (Spec 16 section 13.2).
        navigate({ pathname: "/research/alphas", search: `?${query.toString().replaceAll("%2C", ",")}` });
        return;
      }
      navigate(appAddress(to));
    },
    [navigate],
  );

  // A link of an earlier build opened the alpha over the library; on a PC the alpha has a page of its own.
  if (platform === "pc" && opened) {
    return <Navigate to={`/research/alphas/${encodeURIComponent(opened)}`} replace />;
  }

  if (fromTab !== null) {
    const next = new URLSearchParams(params);
    next.delete("tab");
    if (fromTab === "pool") {
      next.set("view", "pool");
    }
    return <Navigate to={`/research/alphas${next.size > 0 ? `?${next.toString().replaceAll("%2C", ",")}` : ""}`} replace />;
  }

  return (
    <NowProvider now={minute}>
      <UpdatingMark />
      <AlphasScreen
        api={api}
        poolApi={poolApi}
        universe={universe}
        now={nowIso}
        onNavigate={onNavigate}
        place={alphasPlaceOf(placeParams(params))}
      />
    </NowProvider>
  );
}

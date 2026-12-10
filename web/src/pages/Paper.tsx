import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { DriftCard } from "../components/paper/DriftCard";
import { UpdatingMark } from "../design/primitives";
import { createPaperApi } from "../screens/paper/client";
import { Paper as PaperScreen } from "../screens/paper/Paper";
import { paperTabOf } from "../screens/paper/screen";
import { appAddress, pathOf, queryOf } from "../screens/runs/links";

const nowIso = () => new Date().toISOString();

/** Paper (S-17, `/paper`): the design's session screen over `paper status`, `paper table` and the four controls, with the
 * drift card of the live accounts as built under it. The session the screen shows is in the address (`?session=`, so the
 * Bot Dock can send it as context) and so is the open table (`?table=decisions`; the fills are the default), so reload, Back
 * and a copied link bring the same view (Spec 16 section 13.2). */
export function Paper() {
  const api = useMemo(() => createPaperApi(), []);
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [session, setSession] = useState<string | null>(null);

  // Every read says which session it is of.
  const named = useMemo(
    () => ({
      view: (...args: Parameters<typeof api.view>) =>
        api.view(...args).then((view) => {
          setSession(view.status.session?.id ?? null);
          return view;
        }),
      control: api.control,
    }),
    [api],
  );

  useEffect(() => {
    if (session !== null && params.get("session") !== session) {
      const next = new URLSearchParams(params);
      next.set("session", session);
      setParams(next, { replace: true });
    }
  }, [session, params, setParams]);

  const onNavigate = useCallback(
    (to: string) => {
      if (pathOf(to) === "/paper") {
        const table = paperTabOf(queryOf(to));
        const next = new URLSearchParams(params);
        if (table === "fills") {
          next.delete("table");
        } else {
          next.set("table", table);
        }
        navigate({ pathname: "/paper", search: next.size > 0 ? `?${next.toString()}` : "" });
        return;
      }
      navigate(appAddress(to));
    },
    [navigate, params],
  );

  return (
    <>
      <UpdatingMark />
      <PaperScreen api={named} now={nowIso} navigate={onNavigate} tab={paperTabOf(params)} />
      <div style={{ marginInline: "auto", maxWidth: "var(--layout-content)", padding: "0 var(--space-5) var(--space-5)" }}>
        <DriftCard />
      </div>
    </>
  );
}

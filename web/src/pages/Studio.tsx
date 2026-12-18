import { useCallback, useMemo } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { showRun } from "../api/runs";
import { UpdatingMark } from "../design/primitives";
import { AlphaStudio } from "../screens/alpha-studio/AlphaStudio";
import { createStudioApi } from "../screens/alpha-studio/client";
import { panelOf } from "../screens/alpha-studio/studioModel";
import { createUniverseApi } from "../screens/alphas/client";
import { appAddress } from "../screens/runs/links";

const now = () => new Date().toISOString();

/** Alpha Studio (S-07, `/research/alphas/<name>`, Spec 16 section 18.7): the file of one alpha in an editor, Lint, Validate, Save and the
 * streamed backtest, the run setup, and the data of the alpha (its universe, with Change data). The run shown in Result is the
 * address's `?run=`, and the panel under the editor is `?panel=`, so a reload and a copied link bring the same view. */
export function Studio() {
  const { name = "" } = useParams();
  const api = useMemo(() => createStudioApi(), []);
  const universe = useMemo(() => createUniverseApi(), []);
  const navigate = useNavigate();
  const [query, setQuery] = useSearchParams();
  const run = query.get("run") ?? undefined;
  const panel = panelOf(query);

  const write = useCallback(
    (key: string, value: string) =>
      setQuery(
        (held) => {
          const next = new URLSearchParams(held);
          next.set(key, value);
          return next;
        },
        { replace: true },
      ),
    [setQuery],
  );

  return (
    <>
      <UpdatingMark />
      <AlphaStudio
        key={name}
        api={api}
        name={name}
        universe={universe}
        now={now}
        panel={panel}
        runId={run}
        restore={(id) => showRun(id).then((shown) => (shown.run.metrics ?? null) as Record<string, number | null> | null)}
        onRun={(id) => write("run", id)}
        onPanel={(address) => write("panel", new URL(address, "http://pc").searchParams.get("panel") ?? "problems")}
        onNavigate={(to) => navigate(appAddress(to))}
      />
    </>
  );
}

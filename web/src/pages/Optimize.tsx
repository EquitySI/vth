import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { sharedOptimizeApi } from "../screens/optimize/client";
import { Optimize as OptimizeForm } from "../screens/optimize/Optimize";
import { OptimizeRun } from "../screens/optimize/OptimizeRun";
import { NowProvider } from "../screens/shared/clock";

function useClock(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

const nowIso = () => new Date().toISOString();

/** Optimize (S-11, PC): the form at `/research/optimize` (`?alpha=<name>` opens it with that alpha, `?from=<id>` with the settings of an
 * earlier optimization) and one optimization at `/research/optimize/:id`, over `optimize --preview`, the streamed `optimize` and `runs show`. */
export function Optimize() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const api = sharedOptimizeApi();
  const clock = useClock();
  const from = params.get("from");
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      {id ? (
        <OptimizeRun key={id} api={api} id={id} now={nowIso} onNavigate={navigate} />
      ) : (
        <OptimizeForm key={`${from ?? ""}:${params.get("alpha") ?? ""}`} api={api} now={nowIso} from={from} alpha={params.get("alpha")} onNavigate={navigate} />
      )}
    </NowProvider>
  );
}

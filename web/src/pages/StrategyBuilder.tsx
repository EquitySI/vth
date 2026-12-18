import { useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { createStrategiesApi } from "../screens/strategy-shared/client";
import { builderMemory } from "../screens/strategy-builder/memory";
import { StrategyBuilder as BuilderScreen } from "../screens/strategy-builder/StrategyBuilder";

const nowIso = () => new Date().toISOString();

/** Strategy builder (S-40, `/research/strategies/new`): Candidates, Correlation, Combine and Results over the strategy commands.
 * The step, the dataset, the profile, the candidates and the fit run are in the address (Spec 16 section 13.2). */
export function StrategyBuilder() {
  const api = useMemo(() => createStrategiesApi(), []);
  const navigate = useNavigate();
  const [query] = useSearchParams();
  return (
    <>
      <UpdatingMark />
      <BuilderScreen api={api} now={nowIso} query={query} navigate={(to, options) => navigate(to, { replace: options?.replace ?? false })} memory={builderMemory} />
    </>
  );
}

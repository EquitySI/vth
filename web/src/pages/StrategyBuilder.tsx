import { useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { createStrategiesApi } from "../screens/strategy-shared/client";
import type { BuilderModel } from "../screens/strategy-builder/model";
import { StrategyBuilder as BuilderScreen, type BuilderMemory } from "../screens/strategy-builder/StrategyBuilder";

const nowIso = () => new Date().toISOString();

/** What the address does not hold (the Combine settings, the filters) stays while the app runs, so Back returns to it. */
let draft: BuilderModel | null = null;
const memory: BuilderMemory = {
  read: () => draft,
  write: (model) => {
    draft = model;
  },
};

/** Strategy builder (S-40, `/strategies/new`): Candidates, Correlation, Combine and Results over the strategy commands.
 * The step, the dataset, the profile, the candidates and the fit run are in the address (Spec 16 section 13.2). */
export function StrategyBuilder() {
  const api = useMemo(() => createStrategiesApi(), []);
  const navigate = useNavigate();
  const [query] = useSearchParams();
  return (
    <>
      <UpdatingMark />
      <BuilderScreen api={api} now={nowIso} query={query} navigate={(to, options) => navigate(to, { replace: options?.replace ?? false })} memory={memory} />
    </>
  );
}

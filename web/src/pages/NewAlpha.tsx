import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { NewAlpha as NewAlphaScreen } from "../screens/alpha-studio/NewAlpha";
import { createStudioApi } from "../screens/alpha-studio/client";
import { createUniverseApi } from "../screens/alphas/client";
import { appAddress } from "../screens/runs/links";

const now = () => new Date().toISOString();

/** New alpha (S-07, `/research/alphas/new`, Spec 16 section 18.7): a name, then which data the alpha reads (a bar size, broker markets and the
 * filter of its universe, with a preview of the symbols it picks), then a template. Create writes `alphas new --data` and opens the
 * alpha in Alpha Studio. */
export function NewAlpha() {
  const api = useMemo(() => createStudioApi(), []);
  const universe = useMemo(() => createUniverseApi(), []);
  const navigate = useNavigate();
  return (
    <>
      <UpdatingMark />
      <NewAlphaScreen api={api} universe={universe} now={now} onNavigate={(to) => navigate(appAddress(to))} />
    </>
  );
}

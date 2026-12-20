import { Navigate } from "react-router-dom";
import { BUILDER_PATH } from "../screens/strategy-builder/address";

/** `/research/strategies/method`, the earlier page of a code method: the code method is now the Code source of the builder's
 * Combine step, so the address opens the builder. */
export function StrategyMethod() {
  return <Navigate to={BUILDER_PATH} replace />;
}

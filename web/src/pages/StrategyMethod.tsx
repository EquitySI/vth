import { useNavigate } from "react-router-dom";
import { CodeMethod } from "../screens/strategy-builder/CodeMethod";

/** The check of a combine method written as code (`/research/strategies/method`): `strategies method-check`, check only. */
export function StrategyMethod() {
  const navigate = useNavigate();
  return <CodeMethod onBack={() => navigate("/research/strategies/new")} />;
}

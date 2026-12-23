import type { MethodParamSchema, MethodSource, WeightMethod } from "../../design/contract/strategies";

// The combine Method: a source (built-in, plugin, code), a method of that source and its parameters, read from a schema and
// checked before anything is sent. A fit takes the built-ins only.

export type { MethodParamSchema, MethodSource } from "../../design/contract/strategies";

export interface BuiltinMethod {
  id: WeightMethod;
  name: string;
  /** One line: what it does. */
  summary: string;
  /** What it needs from the members' returns. */
  needs: string;
}

/** The three methods of the engine, a closed list (Spec 40 section 4.1). */
export const BUILTIN_METHODS: readonly BuiltinMethod[] = [
  { id: "equal", name: "Equal weight", summary: "1 / n each. Ignores how much each member moves.", needs: "Needs nothing but the members." },
  {
    id: "inverse_vol",
    name: "Inverse volatility",
    summary: "Less to a member that moves more. Ignores correlation.",
    needs: "Needs each member's daily volatility over the training days.",
  },
  {
    id: "risk_parity",
    name: "Risk parity",
    summary: "The same share of risk each. Falls back to inverse volatility when it cannot be computed.",
    needs: "Needs the members' covariance over the training days.",
  },
];

/** The sources of the switch. */
export const SOURCES: readonly { id: MethodSource; label: string }[] = [
  { id: "builtin", label: "Built-in" },
  { id: "plugin", label: "Plugin" },
  { id: "code", label: "Code" },
];

/** Why a plugin cannot be chosen, as `strategies methods` says it. */
export const PLUGIN_BLOCKED = "No method plugin exists: there is no discovery and no parameter schema yet.";
/** What a method written as code is here. */
export const CODE_ONLY = "A method written as code is checked, never run: a fit cannot use it. Choose Built-in to fit.";

/** The parameters every built-in method shares (`weights.cap`, `.floor`, `.max_change`). */
export const BUILTIN_PARAMS: readonly MethodParamSchema[] = [
  {
    name: "cap",
    label: "Cap per member",
    type: "float",
    default: 0.2,
    min: 0,
    minExclusive: true,
    max: 1,
    help: "The most one member may hold",
  },
  {
    name: "floor",
    label: "Floor per member",
    type: "float",
    default: 0.01,
    min: 0,
    max: 0.2,
    help: "The least a kept member holds; below the cap",
  },
  {
    name: "max_change",
    label: "Change cap",
    type: "float",
    default: 0.1,
    min: 0,
    minExclusive: true,
    max: 1,
    help: "How far a weight moves between folds; 1.0 turns it off",
  },
];

export type ParamValues = Record<string, string>;
export type ParamProblems = Record<string, string>;

const isNumber = (type: MethodParamSchema["type"]) => type === "int" || type === "float";

/** What is wrong with each typed value, by parameter name; empty when every value is fine. */
export function paramProblems(schema: readonly MethodParamSchema[], values: ParamValues): ParamProblems {
  const problems: ParamProblems = {};
  for (const param of schema) {
    const typed = (values[param.name] ?? "").trim();
    if (param.type === "choice") {
      if (!param.choices?.includes(typed)) {
        problems[param.name] = `${param.label}: choose one of ${(param.choices ?? []).join(", ")}.`;
      }
    } else if (isNumber(param.type)) {
      const value = typed === "" ? Number.NaN : Number(typed);
      if (!Number.isFinite(value)) {
        problems[param.name] = `${param.label}: type a number.`;
      } else if (param.type === "int" && !Number.isInteger(value)) {
        problems[param.name] = `${param.label}: type a whole number.`;
      } else if (param.min !== undefined && (param.minExclusive ? value <= param.min : value < param.min)) {
        problems[param.name] = `${param.label}: ${param.minExclusive ? "above" : "at least"} ${param.min}.`;
      } else if (param.max !== undefined && value > param.max) {
        problems[param.name] = `${param.label}: at most ${param.max}.`;
      }
    }
  }
  return problems;
}

/** The problems of the built-in parameters: each one's range, then that the floor is below the cap. */
export function builtinProblems(values: ParamValues): ParamProblems {
  const problems = paramProblems(BUILTIN_PARAMS, values);
  const cap = Number(values.cap);
  const floor = Number(values.floor);
  if (!problems.floor && !problems.cap && floor >= cap) {
    problems.floor = `Floor per member: below the cap (${values.cap}).`;
  }
  return problems;
}

/** The method the engine takes for a built-in id; a bad id is refused. */
export const isBuiltin = (id: string): id is WeightMethod => BUILTIN_METHODS.some((method) => method.id === id);

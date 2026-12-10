import { poolOf } from "../../api/alphas";
import type { PoolApi, PoolView } from "../../design/contract/alphas";
import { guard } from "../runs/client";

// The design's `PoolApi` over `alphas pool ALPHA...` (`vt.alphas.pool.v1`, Spec 16 section 18.6). The answer is shaped into
// the design's `PoolView`; the PC pushes no pool events, so the pool is asked again when the ticked alphas change.

type PoolAnswer = Awaited<ReturnType<typeof poolOf>>;

/** What the pool is with no alpha ticked: nothing is asked for it. */
export const EMPTY_POOL: PoolView = {
  alphas: [],
  dates: [],
  matrix: [],
  curves: {},
  pool: { sharpe: null, annual_return: null, total_return: 0, mdd: 0, days: 0, start: null, end: null, curve: [] },
  members: [],
  suggestions: [],
};

/** The pool of the answer: the members, the matrix, the curves, the figures and the suggestions. A ticked alpha with no
 * backtest is not in `alphas`, and the screen names it from what was asked. */
export function poolViewOf(answer: PoolAnswer): PoolView {
  return {
    alphas: answer.alphas,
    dates: answer.dates,
    matrix: answer.matrix,
    curves: answer.curves,
    pool: {
      sharpe: answer.pool.sharpe,
      annual_return: answer.pool.annual_return,
      total_return: answer.pool.total_return,
      mdd: answer.pool.mdd,
      days: answer.pool.days,
      start: answer.pool.start,
      end: answer.pool.end,
      curve: answer.pool.curve,
    },
    members: answer.members,
    suggestions: answer.suggestions,
  };
}

export function createPoolApi(): PoolApi {
  return {
    pool: (alphas, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return alphas.length === 0 ? EMPTY_POOL : poolViewOf(await poolOf([...alphas]));
      }, "alphas pool"),
    subscribe: () => () => undefined,
  };
}

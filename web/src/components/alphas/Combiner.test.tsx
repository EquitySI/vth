import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { weightedPoolArgv } from "../../api/commands";
import { setTransport, type Transport } from "../../api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../../lib/i18n";
import { en } from "../../locales/en";
import { vi as viMessages } from "../../locales/vi";
import { Combiner, parseWeight } from "./Combiner";

vi.mock("../Chart", () => ({ Chart: () => <div data-testid="chart" /> }));

const ok = (data: unknown) => ({ ok: true, schema: "vt.alphas.pool.v1", data });
const BASE = {
  alphas: ["alp_a", "alp_b"],
  runs: { alp_a: "r_1", alp_b: "r_2" },
  missing: [],
  matrix: [[1, 0.2], [0.2, 1]],
  counts: [[3, 3], [3, 3]],
  dates: ["2024-01-02", "2024-01-03", "2024-01-04"],
  curves: { alp_a: [0.01, 0.0, 0.02], alp_b: [0.0, 0.01, 0.01] },
  pool: { curve: [0.005, 0.005, 0.015], days: 3, sharpe: 1, annual_return: 0.1, total_return: 0.015, mdd: -0.01, start: "2024-01-02", end: "2024-01-04" },
  members: [],
  suggestions: [],
  candidates: 0,
};
const figures = { days: 3, sharpe: 1.2, annual_return: 0.2, total_return: 0.015, mdd: -0.004, start: "2024-01-02", end: "2024-01-04", vol: 0.1 };

function portfolio(method: string, weights: Record<string, number>) {
  return {
    ...BASE,
    portfolio: {
      method, weights, rule: "union", in_sample: method === "inverse-vol",
      dates: BASE.dates, equity: [0.005, 0.004, 0.015], drawdown: [0, -0.001, 0], alphas_per_day: [2, 2, 2],
      stats: { ...figures, alphas: 2, overlap_days: 3 },
      diversification: { ratio: 1.31, weighted_vol: 0.12, portfolio_vol: 0.09, days: 3, alphas: 2, reason: null },
      table: BASE.alphas.map((alpha) => ({ ...figures, alpha, weight: weights[alpha]! })),
      turnover: { value: null, reason: "not computed" }, notes: [],
    },
  };
}

let calls: string[][] = [];
let fail = false;
const transport: Transport = {
  async run(argv) {
    calls.push(argv);
    if (fail) return { ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "inverse-vol: the volatility of alp_b is zero" } };
    const i = argv.indexOf("--weights");
    if (i >= 0) return ok(portfolio(argv[i + 1]!, argv[i + 1] === "equal" ? { alp_a: 0.5, alp_b: 0.5 } : { alp_a: 0.75, alp_b: 0.25 }));
    return ok(portfolio("custom", { alp_a: 0.6, alp_b: 0.4 }));
  },
  stream() {
    return { cancel() {}, done: new Promise(() => {}) };
  },
};

function show(locale: Locale = "en", base = BASE) {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Combiner base={base} />
      </QueryClientProvider>
    </I18nProvider>,
  );
}

beforeEach(() => {
  calls = [];
  fail = false;
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => setTransport(null));

describe("weightedPoolArgv", () => {
  it("builds the argv the CLI accepts", () => {
    expect(weightedPoolArgv(["a", "b"], "equal")).toEqual(["alphas", "pool", "a", "b", "--no-suggest", "--weights", "equal"]);
    expect(weightedPoolArgv(["a", "b"], "inverse-vol")).toEqual(["alphas", "pool", "a", "b", "--no-suggest", "--weights", "inverse-vol"]);
    expect(weightedPoolArgv(["a", "b"], "custom", { a: 2, b: 0.5 })).toEqual(["alphas", "pool", "a", "b", "--no-suggest", "--weight", "a=2", "--weight", "b=0.5"]);
  });

  it("reads a weight only when it is a finite number above zero", () => {
    expect(parseWeight("2,5")).toBe(2.5);
    for (const bad of ["", "0", "-1", "abc", "Infinity", "NaN"]) expect(parseWeight(bad), bad).toBeNull();
  });
});

describe("Combiner", () => {
  it("asks for equal weights first and shows the risk table", async () => {
    show();
    expect(screen.getByText("Combining the daily returns…")).toBeInTheDocument();
    await screen.findByText("Risk: combined and each alpha on its own days");
    expect(calls[0]).toEqual(weightedPoolArgv(["alp_a", "alp_b"], "equal"));
    expect(screen.getByText("1.31")).toBeInTheDocument();
    expect((screen.getByLabelText("Weight of alp_a") as HTMLInputElement).value).toBe("50.0");
    expect(screen.queryByText(/in-sample, not out of sample/)).toBeNull();
    expect(screen.getByText(/Turnover reduction is not shown/)).toBeInTheDocument();
  });

  it("the Inverse Vol preset fills the editor and says the figures are in-sample", async () => {
    show();
    await screen.findByText("Risk: combined and each alpha on its own days");
    fireEvent.click(screen.getByRole("button", { name: "Inverse Vol" }));
    await screen.findByText(/in-sample, not out of sample/);
    expect(calls.at(-1)).toEqual(weightedPoolArgv(["alp_a", "alp_b"], "inverse-vol"));
    await waitFor(() => expect((screen.getByLabelText("Weight of alp_a") as HTMLInputElement).value).toBe("75.0"));
  });

  it("applies custom weights typed in the editor", async () => {
    show();
    await screen.findByText("Risk: combined and each alpha on its own days");
    fireEvent.change(screen.getByLabelText("Weight of alp_a"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply custom weights" }));
    await waitFor(() => expect(calls.at(-1)).toEqual(["alphas", "pool", "alp_a", "alp_b", "--no-suggest", "--weight", "alp_a=3", "--weight", "alp_b=50"]));
  });

  it("refuses a weight that is not above zero before asking", async () => {
    show();
    await screen.findByText("Risk: combined and each alpha on its own days");
    fireEvent.change(screen.getByLabelText("Weight of alp_b"), { target: { value: "-1" } });
    expect(screen.getByText("Every weight must be a number above zero.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apply custom weights" })).toBeDisabled();
    expect(calls).toHaveLength(1);
  });

  it("shows the server's error", async () => {
    fail = true;
    show();
    await screen.findByText(/the volatility of alp_b is zero/);
  });

  it("needs two alphas", () => {
    show("en", { ...BASE, alphas: ["alp_a"] });
    expect(screen.getByText(/Put 2 or more alphas/)).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("speaks Vietnamese", async () => {
    show("vi");
    fireEvent.click(await screen.findByRole("button", { name: "Inverse Vol" }));
    await screen.findByText(/không phải out of sample/);
    expect(screen.getByText("Rủi ro: kết hợp và từng alpha trên các ngày của riêng nó")).toBeInTheDocument();
  });

  it("has every combiner string in both locales with the same placeholders", () => {
    const keys = Object.keys(en).filter((k) => k.startsWith("combiner.")) as (keyof typeof en)[];
    expect(keys.length).toBeGreaterThan(20);
    const names = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const key of keys) {
      expect(viMessages[key].trim(), key).not.toBe("");
      expect(names(viMessages[key]), key).toEqual(names(en[key]));
    }
  });
});

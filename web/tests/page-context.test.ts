import { renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { contextUrlOf, usePageContext } from "../src/components/dock/usePageContext";

/** The characters of a query `--context-url` accepts. */
const ACCEPTED = /^[A-Za-z0-9._~%=&-]*$/;

const queryOf = (url: string | null) => url?.split("?")[1] ?? "";

const pageAt = (address: string) =>
  renderHook(() => usePageContext(), {
    wrapper: ({ children }: { children: ReactNode }) => createElement(MemoryRouter, { initialEntries: [address] }, children),
  }).result.current;

describe("the address sent as page context", () => {
  it("keeps the view, filter and symbol keys of a dataset, in the order of the address", () => {
    const url = contextUrlOf("/research/datasets/majors_60m", "?symbols=BTCUSDT,ETHUSDT&filter=close:gt:100&filter=volume:lt:5&sort=close&dir=desc");
    expect(url).toBe("/research/datasets/majors_60m?symbols=BTCUSDT%2CETHUSDT&filter=close%3Agt%3A100&filter=volume%3Alt%3A5&sort=close&dir=desc");
  });

  it("keeps the SQL text and encodes what the command does not accept", () => {
    const sql = "SELECT symbol, count(*) FROM data GROUP BY symbol";
    const url = contextUrlOf("/research/datasets/majors_60m", `?${new URLSearchParams({ view: "sql", sql }).toString()}`);
    expect(url).toBe("/research/datasets/majors_60m?view=sql&sql=SELECT%20symbol%2C%20count%28%2A%29%20FROM%20data%20GROUP%20BY%20symbol");
    expect(queryOf(url)).toMatch(ACCEPTED);
    expect(queryOf(contextUrlOf("/research/datasets", "?q=(a)*b,c:d é+f#"))).toMatch(ACCEPTED);
  });

  it("keeps the query of a page that names no object", () => {
    expect(contextUrlOf("/research/datasets", "?state=downloaded&venue=binance")).toBe("/research/datasets?state=downloaded&venue=binance");
    expect(contextUrlOf("/alerts", "")).toBe("/alerts");
  });

  it("drops account in every spelling an address can carry, and keeps the other keys", () => {
    expect(contextUrlOf("/live/accounts", "?account=binance%3Amain")).toBe("/live/accounts");
    expect(contextUrlOf("/live/accounts", "?account=binance:main")).toBe("/live/accounts");
    const spellings = [
      "account",
      "account=",
      "account=a&account=b",
      "%61ccount=binance",
      "%61%63%63%6F%75%6E%74=binance",
      "%2561ccount=binance",
      "ACCOUNT=binance",
      "account+=binance",
      "account%00=binance",
    ];
    for (const spelling of spellings) {
      expect(contextUrlOf("/trading/orders", `?state=open&${spelling}&page=2`), spelling).toBe("/trading/orders?state=open&page=2");
    }
    expect(contextUrlOf("/trading/orders", "?accounts=2&q=account")).toBe("/trading/orders?accounts=2&q=account");
  });

  it("takes an address of 8,000 characters and none of 8,001", () => {
    const head = "/research/datasets/x?sql=";
    const longest = contextUrlOf("/research/datasets/x", `?sql=${"a".repeat(8000 - head.length)}`);
    expect(longest).toHaveLength(8000);
    expect(contextUrlOf("/research/datasets/x", `?sql=${"a".repeat(8001 - head.length)}`)).toBeNull();
    // The limit counts the encoded text.
    expect(contextUrlOf("/research/datasets/x", `?sql=${"(".repeat(3000)}`)).toBeNull();
    // A removed key does not count.
    expect(contextUrlOf("/research/datasets/x", `?account=${"a".repeat(9000)}&page=2`)).toBe("/research/datasets/x?page=2");
  });

  it("sends the path alone for an address too long to send, and says the address shown", () => {
    const search = `?sql=${"a".repeat(9000)}`;
    const page = pageAt(`/research/datasets/x${search}`);
    expect(page.contextUrl).toBe("/research/datasets/x");
    expect(page.url).toBe(`/research/datasets/x${search}`);
  });
});

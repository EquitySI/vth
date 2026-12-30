import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChangeJobState, JobDownload } from "../../api/plugins";
import { translate } from "../../i18n/translate";
import { readPluginsAddress } from "./address";
import { reviewOf, type Job } from "./change";
import { JobProgress } from "./JobProgress";
import { Plugins } from "./Plugins";
import { fakeApi, offers, prepared, VN30 } from "./testing";

// The download of a dataset in the job of the change modal (FINAL-6706): the request that runs, its symbol and the rows so
// far over the bar; at the end the rows and symbols of the dataset, and the symbols without data. A failed or cancelled
// download changed nothing. A change that downloads nothing, or an older server, shows what it did.

const REQUEST = { action: "install" as const, id: VN30.id, version: "1.0.0" };
const REVIEW = reviewOf(prepared({ kind: "dataset", action: "install", name: VN30.id, version: "1.0.0" }, { kind: "dataset" }), "install", VN30.id);
const RUNNING: JobDownload = { requests_done: 11, requests_total: 340, rows: 48_200, symbol: "BTCUSDT", symbols: null, skipped: null };
const ENDED: JobDownload = { requests_done: 340, requests_total: 340, rows: 125_300, symbol: null, symbols: 20, skipped: 0 };

function show(over: Partial<Job>) {
  const job: Job = { id: "j", kind: "dataset", request: REQUEST, state: "running", stage: "install", error: null, percent: 40, log: [], ...over };
  return render(<JobProgress review={REVIEW} job={job} item={VN30} tier="community" onGo={() => undefined} />).container;
}

const COUNTS = /Request \d|\d rows? (so|for)|had no data|in your datasets/;

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("a download that runs", () => {
  it("says which request runs, its symbol and how many rows came, over the bar", () => {
    show({ download: RUNNING });
    const request = screen.getByText("Request 12 of 340");
    expect(screen.getByText("BTCUSDT")).toBeInTheDocument();
    expect(screen.getByText("48,200 rows so far")).toBeInTheDocument();
    expect(request.compareDocumentPosition(screen.getByRole("progressbar")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("stays at the last request while it writes, and names no symbol then", () => {
    show({ download: { ...RUNNING, requests_done: 340, symbol: null, rows: 1 } });
    expect(screen.getByText("Request 340 of 340")).toBeInTheDocument();
    expect(screen.getByText("1 row so far")).toBeInTheDocument();
    expect(screen.queryByText("BTCUSDT")).toBeNull();
  });

  it("says nothing of requests before the first one", () => {
    expect(show({ download: { ...RUNNING, requests_done: null, requests_total: null, rows: 0, symbol: null } })).not.toHaveTextContent(COUNTS);
  });
});

describe("a download that ended", () => {
  it("says the rows and the symbols, and where they are", () => {
    show({ state: "succeeded", download: ENDED });
    expect(screen.getByText("125,300 rows for 20 symbols. They are in your datasets.")).toBeInTheDocument();
    expect(screen.queryByText(/had no data/)).toBeNull();
    expect(screen.queryByText(/^Request/)).toBeNull();
    expect(screen.getByRole("button", { name: "Open Datasets" })).toBeInTheDocument();
  });

  it("counts the symbols without data", () => {
    show({ state: "succeeded", download: { ...ENDED, skipped: 2 } });
    expect(screen.getByText("2 symbols had no data for this period.")).toBeInTheDocument();
  });

  it("speaks of one row and one symbol in the singular", () => {
    show({ state: "succeeded", download: { ...ENDED, rows: 1, symbols: 1, skipped: 1 } });
    expect(screen.getByText("1 row for 1 symbol. It is in your datasets.")).toBeInTheDocument();
    expect(screen.getByText("1 symbol had no data for this period.")).toBeInTheDocument();
    cleanup();
    show({ state: "succeeded", download: { ...ENDED, rows: 250, symbols: 1 } });
    expect(screen.getByText("250 rows for 1 symbol. They are in your datasets.")).toBeInTheDocument();
  });

  it.each(["failed", "cancelled"] as const)("a %s one changed nothing and shows no count", (state) => {
    const box = show({ state, error: state === "failed" ? "the vendor did not answer" : null, download: RUNNING });
    expect(box).toHaveTextContent("Nothing was changed");
    expect(box).not.toHaveTextContent(COUNTS);
  });
});

describe("a change without the counts", () => {
  it.each([null, undefined])("shows what it did when download is %s", (download) => {
    for (const state of ["running", "succeeded"] as const) {
      expect(show({ state, download })).not.toHaveTextContent(COUNTS);
      cleanup();
    }
    show({ state: "succeeded", download });
    expect(screen.getByText(/^Added to Datasets: /)).toBeInTheDocument();
  });
});

it("reads the counts from the job once a second", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const click = { changes: "click" as const, reason: null, message: null };
  const api = fakeApi({
    offers: offers({ kinds: { js: click, python: click, profile: click, dataset: click }, ui_session: { paired: true, expires_at: "2099-01-01T00:00:00Z", can_pair: true } }),
    review: (request) => prepared(request, { kind: "dataset" }),
  });
  const state: ChangeJobState = { state: "running", stage: "install", percent: 40, log: [], cancel: "open", result: null, error: null };
  api.job.mockResolvedValueOnce({ ...state, download: RUNNING }).mockResolvedValue({ ...state, state: "succeeded", percent: 100, cancel: "closed", download: ENDED });
  render(
    <Plugins
      api={api}
      now={() => new Date().toISOString()}
      copy={() => undefined}
      navigate={() => undefined}
      address={readPluginsAddress(new URLSearchParams(`change=install:${VN30.id}@1.0.0`), "/plugins/marketplace")}
    />,
  );
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(await within(dialog).findByRole("button", { name: /^Download vn30-1d/ }));
  await act(() => vi.advanceTimersByTimeAsync(0));
  await act(() => vi.advanceTimersByTimeAsync(1_100));
  expect(within(dialog).getByText("Request 12 of 340")).toBeInTheDocument();
  await act(() => vi.advanceTimersByTimeAsync(1_100));
  expect(await within(dialog).findByText("125,300 rows for 20 symbols. They are in your datasets.")).toBeInTheDocument();
  expect(api.job).toHaveBeenCalledTimes(2);
});

it("has every sentence in Vietnamese", () => {
  const texts = [
    "Request 12 of 340", "48,200 rows so far", "1 row so far", "125,300 rows for 20 symbols. They are in your datasets.", "250 rows for 1 symbol. They are in your datasets.",
    "1 row for 1 symbol. It is in your datasets.", "2 symbols had no data for this period.", "1 symbol had no data for this period.",
  ];
  expect(texts.filter((text) => translate(text, "vi") === text)).toEqual([]);
  expect(translate("125,300 rows for 20 symbols. They are in your datasets.", "vi")).toMatch(/125,300.*20/);
});

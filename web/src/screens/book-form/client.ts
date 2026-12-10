import { libraryRows } from "../../api/alphas";
import { checkBook, startBook } from "../../api/runs";
import { datasetsList } from "../../api/datasets";
import { profilesList } from "../../api/profiles";
import { ApiError, apiError } from "../../design/contract/common";
import type { BookAlphaChoice, BookApi, BookCheck, BookChoices, BookDatasetChoice, BookProfileChoice } from "../../design/contract/overview";
import { asScreenError, guard } from "../runs/client";

// The design's `BookApi` over the calls of `web/src/api/runs.ts` and the three reads that fill the pickers
// (Spec 16 section 18.33): `profiles list`, `data list` and `alphas library`. Nothing here is computed or mocked: the
// pickers show what those commands answered, Check what `--validate` answered, Start the run the job made.

const KINDS: readonly string[] = ["spot", "stock", "future"];
const PARAM_TYPES: readonly string[] = ["int", "float", "str", "bool"];

interface ProfileRowLike {
  id: string;
  valid: boolean;
  kind?: unknown;
  profile: { currency?: unknown } | null;
}

/** A row of `profiles list` as a picker entry: its kind (`spot` when the row names none) and its currency. */
export function profileChoice(row: ProfileRowLike): BookProfileChoice {
  const kind = typeof row.kind === "string" && KINDS.includes(row.kind) ? (row.kind as BookProfileChoice["kind"]) : "spot";
  const currency = typeof row.profile?.currency === "string" ? row.profile.currency : "";
  return { id: row.id, kind, currency, valid: row.valid && currency !== "" };
}

interface DatasetRowLike {
  id: string;
  valid?: boolean;
  symbols: string[];
  interval: string | null;
  start: string | null;
  end: string | null;
}

/** The day of a dataset's first or last bar: `2024-01-02` of `2024-01-02T00:00:00Z`. */
const dayOf = (time: string | null) => (time ?? "").slice(0, 10);

/** A row of `data list` as a picker entry, with the names of its symbols for a hedge leg's one symbol. */
export function datasetChoice(row: DatasetRowLike): BookDatasetChoice {
  return { id: row.id, symbols: row.symbols.length, interval: row.interval ?? "", start: dayOf(row.start), end: dayOf(row.end), symbol_ids: row.symbols };
}

interface LibraryRowLike {
  name: string;
  error?: string | null;
  params: { name: string; type: string; default: unknown }[];
}

/** A row of `alphas library` as a picker entry with each parameter's default as the text the form shows. */
export function alphaChoice(row: LibraryRowLike): BookAlphaChoice {
  return {
    name: row.name,
    params: row.params.map((param) => ({
      name: param.name,
      type: PARAM_TYPES.includes(param.type) ? (param.type as BookAlphaChoice["params"][number]["type"]) : "str",
      default: param.default === null || param.default === undefined ? "" : String(param.default),
    })),
  };
}

/** The three reads together; an alpha that does not load, or a dataset that is not valid, cannot be a leg and is left out. */
export async function readChoices(): Promise<BookChoices> {
  const [profiles, datasets, alphas] = await Promise.all([profilesList(), datasetsList(), libraryRows()]);
  return {
    profiles: profiles.map((row) => profileChoice(row as unknown as ProfileRowLike)),
    datasets: datasets.filter((row) => row.valid && row.interval !== null).map((row) => datasetChoice(row)),
    alphas: alphas.filter((row) => !row.error).map((row) => alphaChoice(row as unknown as LibraryRowLike)),
  };
}

/** The answer of `--validate`, kept to the two keys the form reads. */
export function checkOf(answer: Partial<BookCheck>): BookCheck {
  const problems = Array.isArray(answer.problems) ? answer.problems : [];
  return {
    ok: answer.ok === true && problems.length === 0,
    problems: problems.map((problem) => ({ field: String(problem.field ?? ""), message: String(problem.message ?? "") })),
  };
}

/** A read of the pickers that failed, as the screen shows it: it can be asked again, so it says so. */
async function reading<T>(read: () => Promise<T>, command: string): Promise<T> {
  try {
    return await read();
  } catch (error) {
    const shown = asScreenError(error, command);
    throw shown instanceof ApiError ? new ApiError({ ...shown.view, retryable: true }) : shown;
  }
}

export function createBookApi(): BookApi {
  return {
    choices: (signal) =>
      reading(async () => {
        signal?.throwIfAborted();
        const choices = await readChoices();
        signal?.throwIfAborted();
        return choices;
      }, "profiles list"),

    check: (book, signal) =>
      guard(async () => {
        signal?.throwIfAborted();
        return checkOf(await checkBook(book));
      }, "backtest --validate"),

    // The job ends with the run it stored (or reused): its id is what the form opens.
    start: (book) =>
      guard(
        () =>
          new Promise((resolve, reject) => {
            const jobId = startBook(book, `book ${book.name || "backtest"}`, (job) => {
              const runId = typeof job.result?.run_id === "string" ? job.result.run_id : null;
              if (job.state === "succeeded" && runId !== null) {
                resolve({ job_id: jobId, run_id: runId });
              } else {
                reject(apiError(job.error?.kind ?? "ERROR", job.error?.message ?? "The book did not start.", { command: "backtest" }));
              }
            });
          }),
        "backtest",
      ),
  };
}

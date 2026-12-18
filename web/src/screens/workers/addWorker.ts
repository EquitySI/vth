import type { AddErrorDetail, AddErrorKind, Worker } from "../../design/contract/workers";
import { AddWorkerError } from "../../design/contract/workers";
import { plural } from "../shared/format";
import { ONLY_AT_MAIN, ONLY_AT_MAIN_WHY } from "./workers";

// Add worker (UX-10), pure: four steps and done. 1 On the worker: `vth nodes pair-code` prints its address, its
// fingerprint and a code. 2 On this main: the address, the code and the fingerprint as the worker's console shows them.
// 3 Compare the fingerprint typed here with the one on the console, group by group: They differ goes back to type it
// again. 4 Scope, then Add: `vth nodes add` dials the worker, trusts only a certificate with that fingerprint, pairs with
// the code and keeps the token. A worker that answers with another fingerprint is refused and nothing is stored.
//
// The design checked the worker's identity before Add (`nodes add --check`); `nodes add` pairs in one call, so the
// fingerprint is compared before it is sent and the main checks it again on the wire. The name is the worker's host
// name: no command names or renames a worker yet.

export type AddStep = "worker" | "main" | "compare" | "scope" | "done";

export const ADD_STEPS: readonly { id: Exclude<AddStep, "done">; label: string }[] = [
  { id: "worker", label: "On the worker" },
  { id: "main", label: "On this main" },
  { id: "compare", label: "Compare the fingerprint" },
  { id: "scope", label: "Scope" },
];

export interface AddFailure {
  kind: AddErrorKind | "OTHER";
  message: string;
  detail: AddErrorDetail;
  /** Which press it answered. */
  at: "check" | "add";
}

export interface AddModel {
  step: AddStep;
  url: string;
  code: string;
  /** As the worker's console shows it: 64 hex digits, colons allowed. */
  fingerprint: string;
  /** The person said the fingerprints differ: back to typing it. */
  differs: boolean;
  failure: AddFailure | null;
  /** A press found a field empty or malformed. */
  tried: boolean;
  added: Worker | null;
}

export const INITIAL_ADD: AddModel = { step: "worker", url: "", code: "", fingerprint: "", differs: false, failure: null, tried: false, added: null };

export type AddAction =
  | { type: "next" }
  | { type: "back" }
  | { type: "url"; text: string }
  | { type: "code"; text: string }
  | { type: "fingerprint"; text: string }
  | { type: "attempt" }
  | { type: "checked" }
  | { type: "failed"; failure: AddFailure }
  | { type: "match" }
  | { type: "differ" }
  | { type: "added"; worker: Worker }
  | { type: "restart" };

const FIX_ON_MAIN: ReadonlySet<AddFailure["kind"]> = new Set(["CODE_WRONG", "CODE_EXPIRED", "RATE_LIMITED", "UNREACHABLE"]);

export function addReducer(model: AddModel, action: AddAction): AddModel {
  switch (action.type) {
    case "next":
      return model.step === "worker" ? { ...model, step: "main" } : model;
    case "back":
      if (model.step === "main") {
        return { ...model, step: "worker", failure: null, tried: false };
      }
      if (model.step === "compare") {
        return { ...model, step: "main", differs: false, failure: null };
      }
      if (model.step === "scope") {
        return { ...model, step: "compare", failure: null };
      }
      return model;
    case "url":
      return { ...model, url: action.text, failure: null };
    case "code":
      return { ...model, code: formatCode(action.text), failure: model.failure?.kind === "RATE_LIMITED" ? model.failure : null };
    case "fingerprint":
      return { ...model, fingerprint: action.text, differs: false, failure: null };
    case "attempt":
      return { ...model, tried: true };
    case "checked":
      return { ...model, step: "compare", failure: null, tried: false, differs: false };
    case "failed":
      // A code or an address to fix is typed on step 2: go back there with the refusal.
      return FIX_ON_MAIN.has(action.failure.kind) ? { ...model, step: "main", failure: action.failure } : { ...model, failure: action.failure };
    case "match":
      return model.step === "compare" ? { ...model, step: "scope" } : model;
    case "differ":
      return model.step === "compare" ? { ...model, step: "main", differs: true } : model;
    case "added":
      return { ...model, step: "done", added: action.worker, failure: null };
    case "restart":
      return INITIAL_ADD;
  }
}

/** The code as it is typed: upper case, dash after the fourth character, at most 8 characters. */
export function formatCode(text: string): string {
  const plain = text.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 8);
  return plain.length > 4 ? `${plain.slice(0, 4)}-${plain.slice(4)}` : plain;
}

/** The worker's address as `vth nodes add` takes it: https://HOST:PORT. */
export function addressOf(url: string): string {
  const text = url.trim().replace(/\/+$/, "");
  return /^https:\/\//i.test(text) ? text : `https://${text}`;
}

export function urlProblem(url: string): string | null {
  const text = url.trim().replace(/^https:\/\//i, "").replace(/\/+$/, "");
  if (text === "") {
    return "Write the worker's address as the console shows it: https://HOST:PORT.";
  }
  if (/^[a-z]+:\/\//i.test(text)) {
    return "A worker on another computer is reached over https only.";
  }
  if (!/^(\[[0-9a-fA-F:.]+\]|[^\s/:[\]]+):\d{2,5}$/.test(text)) {
    return "https://HOST:PORT, like https://100.101.102.140:8765.";
  }
  return null;
}

export function codeProblem(code: string): string | null {
  return code.replace("-", "").length === 8 ? null : "8 characters, shown ABCD-EFGH on the worker's console.";
}

/** The fingerprint without its colons and spaces, lower case. */
export function plainFingerprint(text: string): string {
  return text.replace(/[\s:]/g, "").toLowerCase();
}

export function fingerprintProblem(text: string): string | null {
  return /^[0-9a-f]{64}$/.test(plainFingerprint(text)) ? null : "The 64 hex digits Fingerprint shows on the worker's console; colons may stay.";
}

/** The fingerprint in colon groups, to compare by eye. */
export function groupedFingerprint(text: string): string {
  return (plainFingerprint(text).toUpperCase().match(/.{1,2}/g) ?? []).join(":");
}

/** Whether Next may be pressed: the three fields well formed and no limit running. */
export function canCheck(model: AddModel): boolean {
  return urlProblem(model.url) === null && codeProblem(model.code) === null && fingerprintProblem(model.fingerprint) === null && model.failure?.kind !== "RATE_LIMITED";
}

/** The stepper's states: done, current, next. */
export function stepStates(model: AddModel): { id: string; label: string; state: "done" | "current" | "todo" }[] {
  const at = model.step === "done" ? ADD_STEPS.length : ADD_STEPS.findIndex((step) => step.id === model.step);
  return ADD_STEPS.map((step, index) => ({ ...step, state: index < at ? "done" : index === at ? "current" : "todo" }));
}

export function failureOf(error: unknown, at: AddFailure["at"]): AddFailure {
  if (error instanceof AddWorkerError) {
    return { kind: error.kind, message: error.message, detail: error.detail, at };
  }
  const message = error instanceof Error ? error.message : String(error);
  const remote = message.startsWith(ONLY_AT_MAIN);
  return { kind: remote ? "NOT_AT_CONSOLE" : "OTHER", message, detail: {}, at };
}

export interface FailureWords {
  title: string;
  body: string;
  /** What was tried, one line each (unreachable). */
  lines: readonly string[];
  /** The flow cannot go on from here: a new code or another worker is needed. */
  stop: boolean;
}

/** Each refusal in words: what happened, what to do, and which side must act. */
export function failureWords(failure: AddFailure, url: string, mainName: string): FailureWords {
  const detail = failure.detail;
  switch (failure.kind) {
    case "CODE_WRONG":
      return {
        title: "The code is wrong, used or expired",
        body:
          detail.attempts_left === undefined
            ? "Read the code again on the worker's console, or make a new one there with vth nodes pair-code. A few wrong codes in a row stop the worker taking codes for a while."
            : `${plural(detail.attempts_left, "try", "tries")} left before the worker stops taking codes for a minute. Read the code again on the worker's console, or make a new one there.`,
        lines: [],
        stop: false,
      };
    case "RATE_LIMITED":
      return {
        title: "Too many wrong codes",
        body: `The main takes a code again in ${detail.retry_after ?? 60} s. The limit keeps a code from being guessed.`,
        lines: [],
        stop: false,
      };
    case "CODE_EXPIRED":
      return {
        title: "The code expired",
        body: "A code lasts at most 15 minutes and works once. Make a new one at the worker's console with vth nodes pair-code.",
        lines: [],
        stop: false,
      };
    case "UNREACHABLE":
      return {
        title: `Cannot reach ${url.trim() || "the worker"}`,
        body: "Check that the worker is serving (vth serve --node) and that this main reaches it on the LAN or the VPN.",
        lines: detail.tried ?? [],
        stop: false,
      };
    case "VERSION_SKEW": {
      const range = detail.needs ? `${detail.needs.min} to ${detail.needs.max}` : "a version this main accepts";
      return detail.side === "main"
        ? {
            title: `Update this side: ${mainName}, the main`,
            body: `The worker runs ${detail.version ?? "a newer version"}, newer than this main accepts. Update the main to ${range}, then pair again with a new code.`,
            lines: [],
            stop: true,
          }
        : {
            title: "Update this side: the worker",
            body: `The worker runs ${detail.version ?? "an older version"}; this main accepts ${range}. Update vth on the worker, then pair again with a new code.`,
            lines: [],
            stop: true,
          };
    }
    case "ALREADY_PAIRED":
      return {
        title: `Already paired as ${detail.worker ?? "a worker"}`,
        body: `This computer already works for this main. Open ${detail.worker ?? "it"} in Workers, or revoke it first to pair it again.`,
        lines: [],
        stop: true,
      };
    case "NODE_ID_CLASH":
      return {
        title: "This worker needs its own identity",
        body: `Its node id is the same as ${detail.worker ?? "another worker"}'s: it looks like a cloned machine. Give it a new node identity at its own console, then make a new code.`,
        lines: [],
        stop: true,
      };
    case "FINGERPRINT_DIFFERS":
      return {
        title: "Stop: the fingerprint differs",
        body: `The computer at ${url.trim() || "that address"} answered with another certificate than the fingerprint you typed. Something else may be answering there. Nothing was stored and no code was sent. Check the address and the network, make a new code on the worker, then start again.`,
        lines: [],
        stop: true,
      };
    case "NOT_AT_CONSOLE":
      return { title: ONLY_AT_MAIN, body: ONLY_AT_MAIN_WHY, lines: [], stop: true };
    case "OTHER":
      return { title: failure.at === "add" ? "The worker was not added" : "The check did not work", body: failure.message, lines: [], stop: false };
  }
}

/** The example of what `vth nodes pair-code` prints at the worker's console. */
export function exampleConsole(code: string, fingerprint: string, listen: string): string {
  return [
    "Node         n_3f9a1c2b7d4e5f60",
    `Address      https://${listen}`,
    `Fingerprint  ${fingerprint}`,
    `Code         ${code}`,
    "Expires      2026-12-19T10:05:00Z (in 5 min)",
    "",
    "On the main, run:",
    `  vth nodes add https://${listen} --code ${code} --fp ${fingerprint}`,
  ].join("\n");
}

/** What a worker may do, and never. */
export const WORKER_MAY: readonly string[] = ["Run backtests", "Run optimizations", "Download data that needs no broker login", "Run alpha checks"];
export const WORKER_NEVER: readonly string[] = [
  "Hold accounts or keys",
  "Trade live or on paper",
  "Run schedules",
  "Install plugins from here (only at its own console)",
];

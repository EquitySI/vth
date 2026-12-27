import type { Alert } from "../../design/contract/alerts";
import { isPlainLine } from "../../design/contract/chatList";
import { own } from "../../design/i18n/own";

// What an alert says, in one place for the Feed and Activity: why in a list, where a row has two lines; what to do as well where
// it is opened. The computer writes its lines for a person at the PC: some name a
// command or the code of an error. Those are said here in the app's own words, by the kind and its facts (Spec 30 section 14.3).

const CUT_OFF = "The run was cut off, or it had not begun yet. The PC does not run it again: look at what it did before you run it yourself.";

/** What an agent's or a command's scheduled run left, by the end of its title. */
const SCHEDULED: [RegExp, string][] = [
  [/a scheduled order was refused$/, "An order of this run did not go through. The schedule has its runs."],
  [/a scheduled turn did not start$/, "The turn did nothing this time. The schedule has its runs."],
  [/a scheduled command failed$/, "The command of this run ended in error. The schedule has its runs."],
  [/a scheduled run did not finish$/, CUT_OFF],
];

/** Why a live session ended, by the code of its end (Spec 33 sections 14.8 and 14.9), and what to do. */
const STOPPED: Record<string, string> = {
  LIVE_SESSION_HALTED: "The account is halted. Resume it on the PC, then start the session again there.",
  LIVE_SESSION_STOPPED: "Its process was ended, or its request cannot be read; nobody asked vth to stop it. Start the session again on the PC.",
  LIVE_SESSION_DEMO_ONLY: "The account is not proved to be a demo account, and a session runs on no other.",
  LIVE_SESSION_CLOCK: "The clock of the PC does not fit the time of a bar, or it went back. Check it, then start the session again on the PC.",
  LIVE_SESSION_UNSETTLED: "The result of an order is not known. Look at the open orders at the venue, then start the session again on the PC.",
  LIVE_SESSION_CRASHING: "The session crashed 5 times in 60 minutes and does not come back by itself. Look at it on the PC.",
  LIVE_SESSION_FAILING: "Three bars in a row failed. Look at the open orders at the venue, then start the session again on the PC.",
};
const NO_ANSWER = "The venue gave no good answer for 24 hours. Nothing is sent. Start the session again on the PC.";
const STOPPED_ELSE = "An error ended the session. Look at the open orders at the venue, then start the session again on the PC.";

const NO_BAR = /^No new bar(?: of (.+))? since (\d\d:\d\d) UTC\./;

function noBar(message: string): string {
  const [, dataset, since] = NO_BAR.exec(message) ?? [];
  return `No new bar${dataset ? ` of ${own(dataset)}` : ""}${since ? ` since ${since} UTC` : ""}. Check the data feed on the PC.`;
}

/** The words here that a small phone cuts in a list, and what a list says for them. */
const SHORT: Readonly<Record<string, string>> = {
  [CUT_OFF]: "The run was cut off or had not begun.",
  [STOPPED["LIVE_SESSION_HALTED"]!]: "The account is halted.",
  [STOPPED["LIVE_SESSION_STOPPED"]!]: "Its process ended, or its request cannot be read.",
  [STOPPED["LIVE_SESSION_DEMO_ONLY"]!]: "The account is not proved to be a demo one.",
  [STOPPED["LIVE_SESSION_CLOCK"]!]: "The clock of the PC does not fit the bars.",
  [STOPPED["LIVE_SESSION_UNSETTLED"]!]: "The result of an order is not known.",
  [STOPPED["LIVE_SESSION_CRASHING"]!]: "The session crashed 5 times in 60 minutes.",
  [STOPPED["LIVE_SESSION_FAILING"]!]: "Three bars in a row failed.",
  [NO_ANSWER]: "The venue gave no good answer for 24 hours.",
  [STOPPED_ELSE]: "An error ended the session.",
};

type Said = Pick<Alert, "kind" | "message"> & { title: string; details: Readonly<Record<string, unknown>> };

/** The line of an alert in a list. */
export function alertLine(alert: Said): string | null {
  const text = alertText(alert);
  return text === null ? null : (SHORT[text] ?? text);
}

/** What an alert says where it is open; null: the computer's line is no plain one, and there are no words for it. */
export function alertText({ kind, title, message, details }: Said): string | null {
  if (kind === "live_session_stopped") {
    const code = String(details["code"]);
    // Two ends share this code, and only the line of the computer tells them apart.
    return code === "LIVE_SESSION_FAILING" && message.includes("24 hours") ? NO_ANSWER : (STOPPED[code] ?? STOPPED_ELSE);
  }
  if (kind === "live_session_waiting" && details["reason"] === "FEED") {
    return noBar(message);
  }
  return SCHEDULED.find(([end]) => end.test(title))?.[1] ?? (isPlainLine(message) ? message : null);
}

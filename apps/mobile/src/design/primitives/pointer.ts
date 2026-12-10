// What the label of a chart says about a point (Spec 16 section 17.4): the time as the person's local time with
// its zone, UTC on a second line, and for a point that stands for several bars their first and last time and how
// many they are.

export interface Zone {
  /** The abbreviation written after a local time. */
  label: string;
  /** Minutes ahead of UTC. */
  offsetMinutes: number;
}

/** The viewer's zone in this design: one fixed zone, so a screenshot is the same on every machine. A port reads
 * the device's own zone and its abbreviation here. */
export const LOCAL_ZONE: Zone = { label: "ICT", offsetMinutes: 7 * 60 };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const two = (n: number) => String(n).padStart(2, "0");

// A date with its time stays whole: a line breaks only around the word "to".
const NBSP = "\u00a0";

function clockAt(ms: number, offsetMinutes: number): { day: string; time: string } {
  const date = new Date(ms + offsetMinutes * 60_000);
  return {
    day: `${date.getUTCDate()}${NBSP}${MONTHS[date.getUTCMonth()] ?? ""}${NBSP}${date.getUTCFullYear()}`,
    time: `${two(date.getUTCHours())}:${two(date.getUTCMinutes())}`,
  };
}

/** The label's first lines. A single time: "10 Dec 2026 15:00 ICT" and "08:00 UTC" (with its date when that is
 * another day). A bucket: "10 Dec 2026 15:00 to 18:00 ICT", "08:00 to 11:00 UTC" and "4 bars". */
export function pointerTime(t: number, last?: number | null, bars?: number | null, zone: Zone = LOCAL_ZONE): string[] {
  const local = clockAt(t, zone.offsetMinutes);
  const utc = clockAt(t, 0);
  const utcFirst = utc.day === local.day ? utc.time : `${utc.day}${NBSP}${utc.time}`;
  const counted = bars === undefined || bars === null ? [] : [`${new Intl.NumberFormat("en-US").format(bars)}${NBSP}${bars === 1 ? "bar" : "bars"}`];
  if (last === undefined || last === null || last === t) {
    return [`${local.day}${NBSP}${local.time}${NBSP}${zone.label}`, `${utcFirst}${NBSP}UTC`, ...counted];
  }
  const localEnd = clockAt(last, zone.offsetMinutes);
  const utcEnd = clockAt(last, 0);
  const to = (end: { day: string; time: string }, start: { day: string }) => (end.day === start.day ? end.time : `${end.day}${NBSP}${end.time}`);
  return [
    `${local.day}${NBSP}${local.time} to ${to(localEnd, local)}${NBSP}${zone.label}`,
    `${utcFirst} to ${to(utcEnd, utc)}${NBSP}UTC`,
    ...counted,
  ];
}

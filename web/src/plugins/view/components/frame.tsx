import type { ReactNode } from "react";
import { LOCAL_ZONE } from "../../../design/primitives";
import { useNow } from "../../../screens/shared/clock";
import { useT } from "../i18n";
import { ViewFrame } from "../parts/viewstate";
import type { IsoTime, ViewStatus } from "../types";

// The words around every data and chart component (PLG-49): "As of 14:31:07", "3 min old", the placeholder, the empty box and the error
// strip. The plugin sends `status`, `message` and `asOf`; the host writes the rest. The time is the viewer's local time, as the charts write it.

const two = (n: number) => String(n).padStart(2, "0");

/** "14:31:07" in the viewer's zone. */
export function clockText(iso: string): string {
  const date = new Date(Date.parse(iso) + LOCAL_ZONE.offsetMinutes * 60_000);
  return Number.isNaN(date.getTime()) ? "" : `${two(date.getUTCHours())}:${two(date.getUTCMinutes())}:${two(date.getUTCSeconds())}`;
}

/** The age of a time against `now`, in the largest whole unit: "40 s", "3 min", "2 h", "5 d". Never negative. */
export function ageParts(iso: string, now: Date): { unit: "s" | "min" | "h" | "d"; n: number } | null {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) {
    return null;
  }
  const seconds = Math.max(0, Math.floor((now.getTime() - then) / 1000));
  if (seconds < 60) {
    return { unit: "s", n: seconds };
  }
  if (seconds < 3600) {
    return { unit: "min", n: Math.floor(seconds / 60) };
  }
  return seconds < 86_400 ? { unit: "h", n: Math.floor(seconds / 3600) } : { unit: "d", n: Math.floor(seconds / 86_400) };
}

export interface DataFrameProps {
  status?: ViewStatus | undefined;
  message?: string | undefined;
  asOf?: IsoTime | undefined;
  /** The component's own name (a label or a title); falls back to its type. */
  name: string;
  /** Nothing to draw. */
  empty?: boolean | undefined;
  /** The pixels a placeholder keeps. */
  height: number;
  shape?: "block" | "lines" | undefined;
  children: ReactNode;
}

export function DataFrame({ name, status, message, asOf, empty, height, shape, children }: DataFrameProps) {
  const t = useT();
  const now = useNow();
  const age = status === "stale" && asOf ? ageParts(asOf, now) : null;
  return (
    <ViewFrame
      name={name}
      status={status}
      message={message}
      asOf={asOf ? clockText(asOf) : undefined}
      age={age ? t(`{} ${age.unit}`, String(age.n)) : undefined}
      empty={empty}
      height={height}
      shape={shape}
    >
      {children}
    </ViewFrame>
  );
}

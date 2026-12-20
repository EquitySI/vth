import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { firstRunDay } from "../../api/research";
import type { Period } from "../../design/contract/researchHome";
import { PeriodPicker } from "../../design/primitives";
import { dayOf, periodOf, withPeriod } from "../../design/primitives/period";

// The period of the Research pages (Summary, Runs, Strategies, Optimize): read from the address (`?period=7d` by default,
// 30d, 90d, 180d, all, or `custom` with `from` and `to`) and written back to it, so reload, Back and a copied link bring the
// same period. A change of period drops the page number: a page does not mean the same in another period.

/** The period of the address the page is at. */
export function usePeriod(): Period {
  const location = useLocation();
  return periodOf(new URLSearchParams(location.search));
}

/** A text that changes when the period does: a page keys its list with it, so a new period reads again. */
export function periodKey(period: Period): string {
  return period.kind === "quick" ? period.id : `${period.from}..${period.to}`;
}

let earliest: Promise<string | null> | null = null;

/** The day of the first run there is, read once: a custom range cannot start before it. */
export function useEarliest(): string | null {
  const [day, setDay] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    earliest ??= firstRunDay().catch(() => {
      earliest = null;
      return null;
    });
    void earliest.then((found) => {
      if (live) {
        setDay(found);
      }
    });
    return () => {
      live = false;
    };
  }, []);
  return day;
}

/** Forget the first run's day (a test starts a new store). */
export function forgetEarliest(): void {
  earliest = null;
}

export interface PeriodControlProps {
  /** The note at the foot of the popup, for a page whose period filters something other than runs. */
  note?: string | undefined;
  /** More keys a change of period drops from the address, beside `page`. */
  drop?: readonly string[] | undefined;
}

export function PeriodControl({ note, drop = [] }: PeriodControlProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const value = usePeriod();
  const first = useEarliest();
  return (
    <PeriodPicker
      value={value}
      today={dayOf(Date.now())}
      earliest={first}
      note={note}
      onChange={(next) => navigate(withPeriod(`${location.pathname}${location.search}`, next, ["page", ...drop]))}
    />
  );
}

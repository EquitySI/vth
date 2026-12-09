import css from "./alertbell.module.css";
import { useDevice } from "./device";
import { Icon, type IconName } from "./icons";

// The bell of the alerts (Spec 30 section 14.9, Spec 16 section 15): a button that opens the Alerts screen and
// carries the unread count as a badge. The Home header holds it on a phone, the side rail on a tablet. The badge is
// hidden at 0 and reads 99+ above 99. Its colour is the worst severity among the unread alerts and is never the
// only sign of it: the severity has its own icon in the badge and its word in the accessible name.

export type AlertSeverityName = "info" | "warning" | "critical";

export interface AlertBellProps {
  /** Unread alerts. The badge is hidden at 0. */
  unread: number;
  /** The highest severity among the unread alerts; null with none. It colours the badge. */
  worst: AlertSeverityName | null;
  onPress: () => void;
  /** The connection is down: the count is the last one the app saw, so the badge is drawn quiet and named so. */
  dimmed?: boolean | undefined;
  /** The count sits beside the icon instead of over its corner: a bar, where another control comes next. */
  inline?: boolean | undefined;
  /** The round button of the phone's large title. */
  round?: boolean | undefined;
}

const SEVERITY_ICON: Record<AlertSeverityName, IconName> = { info: "info", warning: "alert", critical: "halt" };

/** The count as a badge shows it: 99+ above ninety-nine. */
export function badgeCount(unread: number): string {
  return unread > 99 ? "99+" : String(Math.max(0, Math.trunc(unread)));
}

/** What a screen reader says: "Alerts, 5 unread, worst critical". */
export function bellName(unread: number, worst: AlertSeverityName | null, dimmed: boolean): string {
  if (unread <= 0) {
    return dimmed ? "Alerts, none unread, last count" : "Alerts, none unread";
  }
  const parts = [`Alerts, ${badgeCount(unread)} unread`];
  if (worst) {
    parts.push(`worst ${worst}`);
  }
  if (dimmed) {
    parts.push("last count");
  }
  return parts.join(", ");
}

export function AlertBell({ unread, worst, onPress, dimmed = false, inline = false, round = false }: AlertBellProps) {
  const { platform } = useDevice();
  const shown = unread > 0;
  const name = bellName(unread, worst, dimmed);
  return (
    <button
      type="button"
      className={css.bell}
      data-touch={platform === "app" || undefined}
      data-dimmed={dimmed || undefined}
      data-inline={inline || undefined}
      data-round={round || undefined}
      aria-label={name}
      title={name}
      onClick={onPress}
    >
      <Icon name="bell" size={inline ? 16 : 22} />
      {shown ? (
        <span className={css.badge} data-tone={worst ?? "info"} data-dimmed={dimmed || undefined} aria-hidden="true">
          {worst ? <Icon name={SEVERITY_ICON[worst]} size={14} /> : null}
          <span>{badgeCount(unread)}</span>
        </span>
      ) : null}
    </button>
  );
}

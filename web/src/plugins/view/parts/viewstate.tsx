import type { ReactNode } from "react";
import { useT } from "../i18n";
import css from "../../../design/primitives/viewstate.module.css";
import { Icon } from "../../../design/primitives/icons";

// The states every data and chart component of a plugin's view can be in (PLG-49): ready, loading, empty, error and stale.
// The plugin sends `status` ("loading", "error", "stale"; none means ready), a `message` and `asOf`; a component with no rows or
// points is empty. The host writes the words around it. A placeholder has the size of the thing it stands for, so nothing jumps.

export type ViewStatus = "loading" | "error" | "stale";

export interface ViewFrameProps {
  /** What it is, for the placeholder's name and the strips: "CPU load". */
  name: string;
  status?: ViewStatus | undefined;
  /** The plugin's own words for loading, empty or error. Text only. */
  message?: string | undefined;
  /** "14:31:07": the time of the numbers, written by the screen from `asOf`. The host writes "As of" before it. */
  asOf?: string | undefined;
  /** "3 min": how old the numbers are, for a stale view. */
  age?: string | undefined;
  /** Nothing to draw: no rows, no points. */
  empty?: boolean | undefined;
  /** Pixels the placeholder and the empty box keep, so the page does not jump. */
  height: number;
  /** The component is wide as a row (a table): the placeholder is lines, not a block. */
  shape?: "block" | "lines" | undefined;
  /** An error keeps the last numbers if the plugin sent them: they show, greyed, under the strip. */
  children: ReactNode;
}

export function ViewFrame({ name, status, message, asOf, age, empty, height, shape = "block", children }: ViewFrameProps) {
  const t = useT();
  if (status === "loading") {
    return (
      <div className={css.loading} style={{ minHeight: height }} role="status" aria-busy="true" aria-label={`${t("Loading")} ${name}`} data-shape={shape}>
        <span className={css.bar} />
        <span className={css.bar} data-short="" />
        <span className={css.bar} />
        {message ? <span className={css.words}>{message}</span> : null}
      </div>
    );
  }
  if (empty && status !== "error") {
    return (
      <div className={css.empty} style={{ minHeight: height }}>
        <span className={css.emptyTitle}>{t("No data")}</span>
        {message ? <span className={css.words}>{message}</span> : null}
        {status === "stale" && asOf ? <span className={css.words}>{t("As of {}", asOf)}</span> : null}
      </div>
    );
  }
  return (
    <div className={css.frame} data-status={status}>
      {status === "error" ? (
        <p className={css.strip} data-tone="error" role="alert">
          <Icon name="alert" size={14} />
          <span>{message ?? t("This could not be read.")}</span>
          {empty ? null : <span className={css.kept}>{t("Last values kept.")}</span>}
        </p>
      ) : null}
      {status === "stale" ? (
        <p className={css.strip} data-tone="stale" role="status">
          <Icon name="clock" size={14} />
          <span>{asOf ? t("As of {}", asOf) : t("Not updated")}</span>
          {age ? <span className={css.kept}>{t("{} old", age)}</span> : null}
          {message ? <span className={css.kept}>{message}</span> : null}
        </p>
      ) : null}
      {empty && status === "error" ? <div className={css.errorBox} style={{ minHeight: height }} /> : <div className={css.body} data-kept={status === "error" || undefined}>{children}</div>}
      {status === undefined && asOf ? <p className={css.asOf}>{t("As of {}", asOf)}</p> : null}
    </div>
  );
}

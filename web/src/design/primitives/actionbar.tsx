import type { ReactNode } from "react";
import css from "./actionbar.module.css";
import { useDevice } from "./device";

export interface ActionBarProps {
  /** What the bar is for: screen readers announce it as the group's name. */
  label: string;
  children: ReactNode;
}

/** The bar a list keeps in view while it scrolls: what is picked and the action on it (a select mode).
 * It is the last thing of the screen, so it never hides a row; on a phone it sits above the tab bar. */
export function ActionBar({ label, children }: ActionBarProps) {
  const { platform, widthClass } = useDevice();
  return (
    <div className={css.bar} role="group" aria-label={label} data-above-tabs={(platform === "app" && widthClass === "phone") || undefined}>
      {children}
    </div>
  );
}

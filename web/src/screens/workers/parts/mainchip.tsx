import css from "./mainchip.module.css";
import { NavLink, type NavTarget } from "../../../design/primitives/navlink";

// Which machine this is, at the start of the top bar (UX-10): "This is the main" on the main, "Remote of <main>" on a
// laptop paired to it. It opens Workers. With room in the bar the main's chip says more ("Main: <main> · 6 workers");
// a narrow bar keeps the short words. The dot carries the link's state for a remote, and the words say it too.

export interface MainChipProps extends NavTarget {
  role: "main" | "remote";
  /** The main's name. */
  mainName: string;
  /** Workers paired to the main (revoked ones not counted). */
  workers: number;
  /** A remote reaches its main now. */
  linked: boolean;
  /** What a main is, in one sentence: the chip's title. */
  title: string;
}

export function MainChip({ role, mainName, workers, linked, title, href, onPress }: MainChipProps) {
  const tone = role === "remote" && !linked ? "warning" : role === "remote" ? "info" : "success";
  const count = `${workers} ${workers === 1 ? "worker" : "workers"}`;
  return (
    <NavLink className={css.chip} href={href} onPress={onPress} title={title}>
      <span className={css.dot} data-tone={tone} aria-hidden="true" />
      {role === "main" ? (
        <>
          <span className={css.short}>This is the main</span>
          <span className={css.long}>
            {`Main: ${mainName}`}
            <span className={css.sep} aria-hidden="true">
              ·
            </span>
            {count}
          </span>
        </>
      ) : (
        <span>{linked ? `Remote of ${mainName}` : `Remote of ${mainName}, not reached`}</span>
      )}
    </NavLink>
  );
}

import css from "./mainchip.module.css";
import { NavLink, type NavTarget } from "./navlink";

// Which machine this is, at the start of the top bar (UX-10): "This is the main" on the main, "Remote of <main>" on a
// laptop or desktop app paired to it. It opens Workers. With room in the bar the main's chip says more ("Main: <main> ·
// 6 workers"); a narrow bar keeps the short words. The dot carries the link's state, and the words say it too.

/** How the main is not reached (UX-10 W4): the chip's word. */
export type MainChipLink = "reconnecting" | "offline" | "skew" | "revoked";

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
  /** The main does not answer, refuses this app's version or revoked this computer. */
  link?: MainChipLink | undefined;
}

const LINK_WORD: Record<MainChipLink, string> = { reconnecting: "reconnecting", offline: "offline", skew: "update needed", revoked: "revoked" };
const LINK_TONE: Record<MainChipLink, "info" | "warning" | "danger"> = { reconnecting: "info", offline: "warning", skew: "danger", revoked: "danger" };

export function MainChip({ role, mainName, workers, linked, title, link, href, onPress }: MainChipProps) {
  const tone = link ? LINK_TONE[link] : role === "remote" && !linked ? "warning" : role === "remote" ? "info" : "success";
  const count = `${workers} ${workers === 1 ? "worker" : "workers"}`;
  return (
    <NavLink className={css.chip} href={href} onPress={onPress} title={title}>
      <span className={css.dot} data-tone={tone} aria-hidden="true" />
      {role === "main" && !link ? (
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
      ) : role === "main" && link ? (
        <span>{`Main: ${mainName}: ${LINK_WORD[link]}`}</span>
      ) : (
        <span>{link ? `Remote of ${mainName}: ${LINK_WORD[link]}` : linked ? `Remote of ${mainName}` : `Remote of ${mainName}, not reached`}</span>
      )}
    </NavLink>
  );
}

import { HarnessBadge } from "./harnessbadge";
import css from "./harnessicon.module.css";

// The four harness marks: claude, codex, antigravity (agy), pi agent. 24 x 24, drawn with one stroke colour that
// follows `currentColor`, so a mark reads in the light and the dark theme and at 16 px.
// PLACEHOLDER MARKS, SWAP FOR THE OFFICIAL ASSETS AT BUILD: these are simple geometric drawings of our own (an
// eight-ray burst, a rounded square with a prompt, an arch with a dot, the pi sign), not any vendor's artwork.
// A harness without a mark here has its badge (its initials): never the mark of another one, and no picture of a plugin.

/** The harnesses with a mark of their own. */
export type DrawnHarness = "claude" | "codex" | "antigravity" | "pi";

/** What a screen reader hears for each harness. */
export const HARNESS_LABELS: Record<DrawnHarness, string> = { claude: "claude", codex: "codex", antigravity: "antigravity", pi: "pi agent" };

/** Whether a harness is one of the four with a mark of its own. */
export const isDrawnHarness = (name: string): name is DrawnHarness => Object.hasOwn(HARNESS_LABELS, name);

export const harnessLabel = (name: string): string => (isDrawnHarness(name) ? HARNESS_LABELS[name] : name);

// A brand name is the same in every language; the typings of an SVG element lack the attribute.
const NO_TRANSLATE: Record<string, string> = { translate: "no" };

const RAYS = [0, 45, 90, 135, 180, 225, 270, 315];

function Mark({ harness }: { harness: DrawnHarness }) {
  switch (harness) {
    case "claude":
      return (
        <>
          {RAYS.map((angle) => (
            <path key={angle} d="M12 3.5v5.5" transform={`rotate(${angle} 12 12)`} />
          ))}
        </>
      );
    case "codex":
      return (
        <>
          <rect x="3.5" y="3.5" width="17" height="17" rx="5" />
          <path d="m8 9.5 3 2.5-3 2.5" />
          <path d="M13 15h3.5" />
        </>
      );
    case "antigravity":
      return (
        <>
          <path d="M4.5 20.5V12a7.5 7.5 0 0 1 15 0v8.5" />
          <circle cx="12" cy="13" r="1.6" fill="currentColor" stroke="none" />
        </>
      );
    case "pi":
      return (
        <>
          <path d="M5 7.5h14" />
          <path d="M9 7.5v10.5" />
          <path d="M15 7.5v8.5a2.2 2.2 0 0 0 2.2 2.2H18" />
        </>
      );
  }
}

export interface HarnessIconProps {
  harness: string;
  /** 16 beside text, 24 on its own. */
  size?: 16 | 24 | undefined;
  /** The control or text beside it already names the harness: hide the mark from a screen reader. */
  decorative?: boolean | undefined;
}

export function HarnessIcon({ harness, size = 16, decorative = false }: HarnessIconProps) {
  if (!isDrawnHarness(harness)) {
    return <HarnessBadge harness={harness} size={size} label={decorative ? undefined : harness} />;
  }
  return (
    <svg
      className={css.mark}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={size === 16 ? 2 : 1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      data-harness={harness}
      {...NO_TRANSLATE}
      {...(decorative ? { "aria-hidden": true, focusable: false } : { role: "img", "aria-label": HARNESS_LABELS[harness] })}
    >
      <Mark harness={harness} />
    </svg>
  );
}

/** The four marks side by side at both sizes: the design's reference sheet. */
export function HarnessIconSheet() {
  const all: DrawnHarness[] = ["claude", "codex", "antigravity", "pi"];
  return (
    <ul className={css.sheet} aria-label="Harness marks">
      {all.map((harness) => (
        <li key={harness} className={css.sample}>
          <HarnessIcon harness={harness} size={24} />
          <HarnessIcon harness={harness} size={16} />
          <span>{HARNESS_LABELS[harness]}</span>
        </li>
      ))}
    </ul>
  );
}

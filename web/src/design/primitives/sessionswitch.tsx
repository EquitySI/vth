import css from "./sessionswitch.module.css";
import { Icon } from "./icons";

// The app's chat header: the name of the open session with a chevron, under the agent's name. Pressing it opens the
// sheet that switches the session (the screen draws the sheet). A 44 pt target, the title cut with an ellipsis.

export interface SessionSwitchProps {
  /** The open session's title. */
  title: string;
  /** What the button is for, read before the title: "Switch session". */
  label: string;
  onPress: () => void;
}

export function SessionSwitch({ title, label, onPress }: SessionSwitchProps) {
  return (
    <button type="button" className={css.switch} aria-haspopup="dialog" aria-label={`${label}: ${title}`} onClick={onPress}>
      <span className={css.title} dir="auto">
        {title}
      </span>
      <Icon name="chevronDown" size={16} />
    </button>
  );
}

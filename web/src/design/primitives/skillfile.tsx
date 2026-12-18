import { useCallback, useId, useState } from "react";
import { useDevice } from "./device";
import { Icon } from "./icons";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import css from "./skillfile.module.css";

// The SKILL.md of a skill in a popover (UX-07 E1): an icon button at the end of a row opens the file, read only, in the one
// popover look. It closes on Escape and on a press outside and the focus goes back to the button (usePopup, layers.ts).

export interface SkillFileProps {
  /** The skill's name, as the button says it. */
  name: string;
  /** The file as the agent reads it. */
  text: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

// A file is code: it keeps its line breaks and is never translated.
const scrollable = { tabIndex: 0 } as const;

export function SkillFile({ name, text, open, onOpenChange }: SkillFileProps) {
  const { platform } = useDevice();
  const id = useId();
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const close = useCallback(() => onOpenChange(false), [onOpenChange]);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "end");
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.trigger}
        data-touch={platform === "app" || undefined}
        aria-label={`Show SKILL.md of ${name}`}
        title={`Show SKILL.md of ${name}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${id}-popup` : undefined}
        onClick={() => onOpenChange(!open)}
      >
        <Icon name="file" size={14} />
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div ref={popup} id={`${id}-popup`} className={`${menu.popup} ${css.popup}`} style={style} data-sheet={sheet || undefined} data-platform={platform} role="dialog" aria-label={`SKILL.md of ${name}`}>
            <div className={css.head}>
              <h2 className={css.title} translate="no">{`${name}/SKILL.md`}</h2>
              <button
                type="button"
                className={css.close}
                aria-label={`Close SKILL.md of ${name}`}
                onClick={() => {
                  close();
                  trigger?.focus();
                }}
              >
                <Icon name="close" size={14} />
              </button>
            </div>
            <pre className={css.text} translate="no" dir="ltr" {...scrollable}>
              {text}
            </pre>
          </div>
        </Portal>
      ) : null}
    </>
  );
}

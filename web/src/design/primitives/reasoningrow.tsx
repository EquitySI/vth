import { useId, useLayoutEffect, useRef, useState } from "react";
import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./reasoningrow.module.css";
import { Spinner } from "./spinner";

// The reasoning of a turn: a row that reads "Thinking" with a spinner and the last line while it streams, and
// "Thought for 12 s" when it is done, closed. Open, it shows the muted text, 12 lines at most before "Show all".

export interface ReasoningRowProps {
  streaming: boolean;
  /** Seconds the thinking took; null while it streams. */
  seconds: number | null;
  text: string;
  /** Drawn open from the start. */
  defaultOpen?: boolean | undefined;
}

function lastLine(text: string): string {
  const lines = text.split("\n").filter((line) => line.trim() !== "");
  return lines[lines.length - 1] ?? "";
}

export function ReasoningRow({ streaming, seconds, text, defaultOpen = false }: ReasoningRowProps) {
  const { platform } = useDevice();
  const [open, setOpen] = useState(defaultOpen);
  const [all, setAll] = useState(false);
  const [long, setLong] = useState(false);
  const body = useRef<HTMLParagraphElement>(null);
  const id = useId();
  // Whether the text is more than 12 lines: only a drawn text can tell.
  useLayoutEffect(() => {
    const element = body.current;
    if (element && !all) {
      setLong(element.scrollHeight > element.clientHeight + 1);
    }
  }, [open, text, all]);
  const title = streaming ? "Thinking" : seconds === null ? "Thought" : `Thought for ${seconds} s`;
  return (
    <div className={css.row}>
      <button
        type="button"
        className={css.head}
        data-touch={platform === "app" || undefined}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
      >
        {streaming ? <Spinner /> : <Icon name="sparkles" size={14} />}
        <span className={css.title}>{title}</span>
        {streaming && !open ? <span className={css.last} translate="no">{lastLine(text)}</span> : null}
        <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
      </button>
      {open ? (
        <div id={id} className={css.body}>
          <p ref={body} className={css.text} data-clamped={!all || undefined} dir="auto" translate="no">
            {text}
          </p>
          {long || all ? (
            <button type="button" className={css.more} onClick={() => setAll(!all)}>
              {all ? "Show less" : "Show all"}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

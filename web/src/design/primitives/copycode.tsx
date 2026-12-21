import { Button } from "./controls";
import css from "./copycode.module.css";

export interface CopyCodeProps {
  /** What the text is, read before it and in the copy button's name: "Install command". */
  label: string;
  /** The text, as it is copied: a command, a key, a block of JSON. */
  value: string;
  /** Put `value` on the clipboard. The route does it; a screen never touches the browser. */
  onCopy: () => void;
  /** It was copied just now: the button says so and a screen reader hears it. */
  copied?: boolean | undefined;
  /** Break long lines inside the box instead of scrolling sideways: a key, a block of JSON. */
  wrap?: boolean | undefined;
  /** The button's words when "Copy" is too little ("Copy prompt"); its name is then these words alone. */
  copyLabel?: string | undefined;
}

/** A command, a key or a block of text in a box with its Copy button beside it. The box scrolls sideways
 * (and takes the focus, so a keyboard can scroll it) unless `wrap` breaks its lines. */
export function CopyCode({ label, value, onCopy, copied = false, wrap = false, copyLabel }: CopyCodeProps) {
  // A box that scrolls takes the focus (WCAG 2.1.1; axe: scrollable-region-focusable).
  const scrollable = { tabIndex: 0 } as const;
  return (
    <div className={css.box}>
      <div className={css.row}>
        <pre className={css.code} data-wrap={wrap || undefined} aria-label={label} dir="ltr" {...scrollable}>
          <code translate="no">{value}</code>
        </pre>
        <Button
          variant="secondary"
          size="sm"
          icon={copied ? "check" : "copy"}
          label={copied ? "Copied" : (copyLabel ?? "Copy")}
          {...(copyLabel ? {} : { context: label })}
          onPress={onCopy}
        />
      </div>
      <span className={css.live} role="status">
        {copied ? `${label} copied to the clipboard` : ""}
      </span>
    </div>
  );
}

import { CopyCode } from "./copycode";
import { Icon } from "./icons";
import css from "./installmethod.module.css";

// How an entry is installed (PLG-29), always under what it is. Two parts, both built by the page from the entry's id,
// kind, version and commit and never from the author's text: the command line (the same call as the click, with a
// Copy button) and the by-hand steps. When the click cannot work here the reason shows on top, the command stays
// visible, and the reader knows why the button is off.

/** One by-hand line: a sentence, or a command to copy. */
export interface ManualLine {
  text: string;
  /** The line is a command: drawn as code with its own Copy button. */
  command?: boolean | undefined;
}

export interface InstallMethodProps {
  /** The command: `vth plugins install kimnt93/dnse-data --version 1.0.0`. */
  cli: string;
  /** The by-hand steps, one a line. */
  manual: readonly ManualLine[];
  /** Why the click and the command cannot work here; null when they can. */
  refusal: string | null;
  /** The text that was copied just now, if any: its Copy button says Copied. */
  copied: string | null;
  /** Put a command on the clipboard. The route does it; a screen never touches the browser. */
  onCopy: (text: string) => void;
}

export function InstallMethod({ cli, manual, refusal, copied, onCopy }: InstallMethodProps) {
  return (
    <section className={css.method} aria-label="How to install">
      {refusal ? (
        <p className={css.refusal} role="note">
          <Icon name="alert" size={16} />
          <span>{refusal}</span>
        </p>
      ) : null}
      <div className={css.part}>
        <h3 className={css.heading}>Command line</h3>
        <p className={css.note}>The Install button runs this same command.</p>
        <CopyCode label="Install command" value={cli} wrap copied={copied === cli} onCopy={() => onCopy(cli)} />
      </div>
      <div className={css.part}>
        <h3 className={css.heading}>By hand</h3>
        <ol className={css.steps}>
          {manual.map((line, at) => (
            <li key={`${at}:${line.text}`}>
              {line.command ? <CopyCode label="Command" value={line.text} wrap copied={copied === line.text} onCopy={() => onCopy(line.text)} /> : line.text}
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

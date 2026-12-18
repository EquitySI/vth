import { Button } from "./controls";
import { Icon } from "./icons";
import css from "./notice.module.css";

/** One muted line in the transcript: the harness was switched, Home was renewed, the turn was stopped by you. */
export function NoticeLine({ children, action, command }: { children: string; action?: { label: string; onPress: () => void } | undefined; command?: string | undefined }) {
  return (
    <p className={css.line}>
      {command ? (
        <>
          <span className={css.commandChip}>command</span>
          <code className={css.commandText} translate="no" dir="ltr">
            {command}
          </code>
        </>
      ) : (
        <Icon name="info" size={14} />
      )}
      <span className={css.text}>{children}</span>
      {action ? <Button size="sm" variant="ghost" label={action.label} onPress={action.onPress} /> : null}
    </p>
  );
}

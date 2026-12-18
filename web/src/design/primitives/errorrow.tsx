import { Button } from "./controls";
import { Icon } from "./icons";
import css from "./errorrow.module.css";

export interface ErrorRowProps {
  /** The reason, in words. */
  reason: string;
  onRetry?: (() => void) | undefined;
  /** Offered when the harness is the cause. */
  onSwitch?: (() => void) | undefined;
}

/** A turn that failed, inline where it failed: the reason in words and what can be done about it. */
export function ErrorRow({ reason, onRetry, onSwitch }: ErrorRowProps) {
  return (
    <div className={css.row} role="group" aria-label="The reply failed">
      <span className={css.icon}>
        <Icon name="alert" size={16} />
      </span>
      <div className={css.body}>
        <span className={css.title}>The reply failed</span>
        <p className={css.reason}>{reason}</p>
        {onRetry || onSwitch ? (
          <div className={css.actions}>
            {onRetry ? <Button size="sm" variant="secondary" icon="refresh" label="Retry" onPress={onRetry} /> : null}
            {onSwitch ? <Button size="sm" variant="ghost" label="Switch harness" onPress={onSwitch} /> : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}

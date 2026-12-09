import css from "./rowswitch.module.css";
import { useDevice } from "./device";
import { usePending } from "./pending";

// A switch in a table row: the column says what it turns on, so it draws no label of its own. The name is
// read, and the button around the track gives it a target of its own.

export function RowSwitch({
  label,
  checked,
  onChange,
  disabled,
}: {
  label: string;
  checked: boolean;
  /** A promise it returns shows the switch working until it settles, and it takes no second press. */
  onChange: (checked: boolean) => unknown;
  disabled?: boolean | undefined;
}) {
  const { platform } = useDevice();
  const [pending, track] = usePending();
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={css.target}
      data-touch={platform === "app" || undefined}
      aria-busy={pending || undefined}
      disabled={disabled}
      onClick={() => {
        if (!pending) {
          track(onChange(!checked));
        }
      }}
    >
      <span className={css.track}>
        <span className={css.thumb} />
      </span>
    </button>
  );
}

import css from "./rowswitch.module.css";
import { useDevice } from "./device";
import { useBusy, useSlowTitle } from "./busy";
import { Spinner } from "./spinner";

// A switch in a table row: the column says what it turns on, so it draws no label of its own. The name is
// read, and the button around the track gives it a target of its own.

export function RowSwitch({
  label,
  checked,
  onChange,
  disabled,
  busy,
  tab,
}: {
  label: string;
  checked: boolean;
  /** A promise it returns shows the switch working until it settles, and it takes no second press. */
  onChange: (checked: boolean) => unknown;
  disabled?: boolean | undefined;
  /** The change is on its way, drawn so (the gallery). */
  busy?: boolean | undefined;
  /** In a `DataTable` cell: 0 only when the row has the focus. */
  tab?: 0 | -1 | undefined;
}) {
  const { platform } = useDevice();
  const { busy: waiting, slow, press } = useBusy({ kind: "write" });
  const pending = Boolean(busy) || waiting;
  const title = useSlowTitle(pending && slow);
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={css.target}
      data-touch={platform === "app" || undefined}
      aria-busy={pending || undefined}
      title={title}
      disabled={disabled}
      tabIndex={tab}
      aria-disabled={pending || undefined}
      onClick={() => {
        if (!pending) {
          press(() => onChange(!checked));
        }
      }}
    >
      <span className={css.track}>
        <span className={css.thumb}>{pending ? <Spinner size="sm" /> : null}</span>
      </span>
    </button>
  );
}

import { useUpdatingMark } from "./updating";
import css from "./updatingmark.module.css";

/** A small pill at the top while something is read again: the page keeps what it shows. It appears only after
 * 250 ms (`useUpdatingMark`), so a quick answer shows nothing, and it is read out once, politely. */
export function UpdatingMark() {
  const updating = useUpdatingMark();
  return (
    <div className={css.place} role="status">
      {updating ? (
        <span className={css.mark}>
          <span className={css.spinner} aria-hidden="true" />
          <span>Updating</span>
        </span>
      ) : null}
    </div>
  );
}

import css from "./fingerprint.module.css";

// A TLS fingerprint a person compares by eye with the one another screen shows: its colon groups in large monospaced
// type, four to a row, numbered by row so the eye keeps its place. Read out whole, as the label and the value.

export interface FingerprintProps {
  /** What it is: "Fingerprint the worker answered with". */
  label: string;
  /** In colon groups: "4F:3A:91:…". */
  value: string;
  /** The groups are greyed: what is shown cannot be trusted (it differed). */
  struck?: boolean | undefined;
}

export function Fingerprint({ label, value, struck = false }: FingerprintProps) {
  const groups = value.split(":");
  const rows: string[][] = [];
  for (let at = 0; at < groups.length; at += 4) {
    rows.push(groups.slice(at, at + 4));
  }
  return (
    <figure className={css.box} data-struck={struck || undefined}>
      <figcaption className={css.label}>{label}</figcaption>
      <span className={css.whole} translate="no">
        {value}
      </span>
      <div className={css.rows} dir="ltr" translate="no" aria-hidden="true">
        {rows.map((row, index) => (
          <div key={row.join(":")} className={css.row}>
            <span className={css.index}>{index + 1}</span>
            {row.map((group, at) => (
              <span key={`${index}-${at}`} className={css.group}>
                {group}
              </span>
            ))}
          </div>
        ))}
      </div>
    </figure>
  );
}

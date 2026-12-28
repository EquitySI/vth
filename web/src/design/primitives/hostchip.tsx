import { Icon } from "./icons";
import css from "./hostchip.module.css";

// The hosts a JS plugin may reach, as the manifest lists them: each origin is a scheme and a host. The scheme
// is a word and an icon (a stream is wss, a request is https), so it never rests on colour. An origin the
// sandbox would refuse (a wildcard, a path, another scheme) says so in words.

export interface HostOrigin {
  /** The scheme the sandbox allows, `host` for the bare host name of a package or a dataset, or null for an origin it refuses. */
  scheme: "wss" | "https" | "host" | null;
  /** What follows the scheme, or the whole text of an origin that has no allowed scheme. */
  host: string;
  /** The origin is exact and allowed. */
  ok: boolean;
}

export interface HostChipsProps {
  /** The group's name, read by screen readers. */
  label: string;
  origins: readonly HostOrigin[];
  /** One origin a line, for a review; the default wraps them in a row, for a table cell. */
  stacked?: boolean | undefined;
}

const SCHEME_ICON = { wss: "zap", https: "lock", host: "globe" } as const;

export function HostChips({ label, origins, stacked = false }: HostChipsProps) {
  return (
    <ul className={css.list} aria-label={label} data-stacked={stacked || undefined}>
      {origins.map((origin) => (
        <li key={`${origin.scheme ?? "?"}:${origin.host}`} className={css.item}>
          <span className={css.chip} data-refused={!origin.ok || undefined}>
            <span className={css.scheme} data-scheme={origin.scheme ?? undefined}>
              <Icon name={origin.ok && origin.scheme ? SCHEME_ICON[origin.scheme] : "alert"} size={14} />
              <span>{origin.ok && origin.scheme ? origin.scheme : "Not allowed"}</span>
            </span>
            <span className={css.host} translate="no" dir="ltr">
              {origin.host}
            </span>
          </span>
        </li>
      ))}
    </ul>
  );
}

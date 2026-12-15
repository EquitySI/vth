import type { ReactNode } from "react";
import { Icon, Stack, Text, type IconName } from "../../../design/primitives";
import css from "./hostchip.module.css";
import quoteCss from "./quote.module.css";

// The hosts an item may reach, as its manifest lists them: a scheme word and icon and the host, one chip each. A JS
// plugin lists origins (`https://` or `wss://`); a package or a dataset lists bare host names (Spec 41 section 5.1),
// drawn as the host they are. Anything else (a wildcard, a path, another scheme) is drawn whole and says so in words.

export interface HostOrigin {
  scheme: "wss" | "https" | "host" | null;
  host: string;
  ok: boolean;
}

// A lower-case host name with an optional port: the rule of `hosts` in a package manifest.
const BARE_HOST = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*(?::[0-9]{1,5})?$/;

export function parseOrigin(origin: string): HostOrigin {
  if (BARE_HOST.test(origin)) {
    return { scheme: "host", host: origin, ok: true };
  }
  const found = /^(wss|https):\/\/(.+)$/.exec(origin);
  const scheme = found ? (found[1] === "wss" ? "wss" : "https") : null;
  const host = found?.[2] ?? "";
  return scheme !== null && !/[*/?#\s]/.test(host) ? { scheme, host, ok: true } : { scheme, host: origin, ok: false };
}

const SCHEME_ICON = { wss: "zap", https: "lock", host: "globe" } as const;

export function HostChips({ label, origins, stacked = false }: { label: string; origins: readonly string[]; stacked?: boolean }) {
  return (
    <ul className={css.list} aria-label={label} data-stacked={stacked || undefined}>
      {origins.map(parseOrigin).map((origin) => (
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

/** Words that are someone else's, set apart so a person judges them as written. Text only. */
export function Quote({ children, by }: { children: string; by: string }) {
  return (
    <figure className={quoteCss.figure}>
      <blockquote className={quoteCss.quote} translate="no">
        {children}
      </blockquote>
      <figcaption className={quoteCss.by}>{by}</figcaption>
    </figure>
  );
}

/** A line with a leading icon: what a plugin can or cannot do. */
export function IconLine({ icon, tone = "default", children }: { icon: IconName; tone?: "default" | "success" | "muted" | "danger"; children: ReactNode }) {
  return (
    <Stack direction="row" gap={2} align="center">
      <Text tone={tone === "default" ? undefined : tone}>
        <Icon name={icon} size={16} />
      </Text>
      <Text>{children}</Text>
    </Stack>
  );
}

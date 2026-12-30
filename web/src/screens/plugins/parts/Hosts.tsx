import type { ReactNode } from "react";
import { HostChips as Chips, Icon, Stack, Text, type HostOrigin, type IconName } from "../../../design/primitives";

export { Quote } from "../../../design/primitives";

// The hosts an item may reach, as its manifest lists them: a scheme word and icon and the host, one chip each. A JS
// plugin lists origins (`https://` or `wss://`); a package or a dataset lists bare host names (Spec 41 section 5.1),
// drawn as the host they are. Anything else (a wildcard, a path, another scheme) is drawn whole and says so in words.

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

export function HostChips({ label, origins, stacked = false }: { label: string; origins: readonly string[]; stacked?: boolean }) {
  return <Chips label={label} origins={origins.map(parseOrigin)} stacked={stacked} />;
}

/** "Connects to" of a plugin: its hosts with the note that belongs under them, or what an empty list means for its kind. */
export function HostList({ label, hosts, reach }: { label: string; hosts: readonly string[]; reach: { none: string; note: string | null } }) {
  if (hosts.length === 0) {
    return <Text>{reach.none}</Text>;
  }
  return (
    <Stack gap={1}>
      <HostChips label={label} origins={hosts} stacked />
      {reach.note === null ? null : (
        <Text size="sm" tone="muted">
          {reach.note}
        </Text>
      )}
    </Stack>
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

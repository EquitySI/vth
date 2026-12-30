import type { ReactNode } from "react";
import type { CatalogItem, EntryNeeds } from "../../api/plugins";
import { shownName } from "../../design/contract/pluginIds";
import { Heading, Stack, Text } from "../../design/primitives";
import { permissionText } from "./change";
import { familyOf } from "./model";
import { HostChips, IconLine, Quote } from "./parts/Hosts";

// What a plugin needs (FINAL-6703): the hosts, the permissions, the credentials and what it sends, from the manifest of the
// version on the page. `needs` is null when that manifest is not known; then the hosts and the permissions of the catalog
// line stand here, which are those of the latest version, and the page says so.

/** "Connects to" with no host. Only a page is held back by its sandbox; the list of a package is what its author says. */
const NO_HOST = {
  js: "Nothing: it cannot reach the internet.",
  python: "It names no host. The list is the author's statement; vth does not enforce it.",
  dataset: "It names no host.",
  profile: "Nothing: it is a file of settings.",
} as const;

export function Needs({ item, needs }: { item: CatalogItem; needs: EntryNeeds | null }) {
  const family = familyOf(item.kind);
  const known = needs !== null;
  const { hosts, permissions } = needs ?? item;
  return (
    <Stack gap={3}>
      <Heading level={2}>What it needs</Heading>
      {known ? null : (
        <Text size="sm" tone="muted">
          As the catalog lists it for the latest version. The review before a change shows what the chosen version asks for.
        </Text>
      )}
      <Part title="Connects to">
        {hosts.length === 0 ? <Text>{known ? NO_HOST[family] : "The catalog lists no host."}</Text> : <HostChips label={`${shownName(item.id, item.tier)} connects to`} origins={hosts} stacked />}
      </Part>
      {family === "js" ? (
        <Part title="Permissions">
          {permissions.length === 0 ? <Text>{known ? "It asks for no permission." : "The catalog lists no permission."}</Text> : null}
          {permissions.map((permission) => (
            <Stack key={permission} gap={0}>
              <IconLine icon="check" tone="success">
                {permissionText(permission)}
              </IconLine>
              <Text variant="mono" tone="muted">
                {permission}
              </Text>
            </Stack>
          ))}
        </Part>
      ) : null}
      {known ? (
        <>
          <Part title="Credentials">
            {needs.credentials.length === 0 ? <Text>None.</Text> : null}
            {needs.credentials.map((field) => (
              <IconLine key={field} icon="key" tone="muted">
                <Text variant="mono" verbatim>
                  {field}
                </Text>
              </IconLine>
            ))}
          </Part>
          <Part title="What it sends">
            {needs.sends.trim() !== "" ? (
              <Quote by="The entry's own words, from its manifest">{needs.sends}</Quote>
            ) : (
              <Text>{family === "js" || family === "profile" ? "Nothing leaves this computer." : "The author names nothing."}</Text>
            )}
          </Part>
        </>
      ) : null}
    </Stack>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Stack gap={2}>
      <Heading level={3}>{title}</Heading>
      {children}
    </Stack>
  );
}

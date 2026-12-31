import type { ReactNode } from "react";
import type { CatalogItem, EntryNeeds } from "../../api/plugins";
import { shownName } from "../../design/contract/pluginIds";
import { Heading, Stack, Text } from "../../design/primitives";
import { permissionText, reachOf } from "./change";
import { familyOf, isSettingsFile } from "./model";
import { HostList, IconLine, Quote } from "./parts/Hosts";

// What a plugin needs (FINAL-6703): the hosts, the permissions, the credentials and what it sends, from the manifest of the
// version on the page. `needs` is null when that manifest is not known; then the hosts and the permissions of the catalog
// line stand here, which are those of the latest version, and the page says so.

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
        <HostList label={`${shownName(item.id, item.tier)} connects to`} hosts={hosts} reach={known ? reachOf(item.kind) : { ...reachOf(item.kind), none: "The catalog lists no host." }} />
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
              <Text>{family === "js" || isSettingsFile(family) ? "Nothing leaves this computer." : "The author names nothing."}</Text>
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

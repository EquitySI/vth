import type { ScreenState } from "../../design/contract/common";
import type { SettingsView, VersionInfo } from "../../design/contract/settings";
import { Button, Dot, GroupList, Notice, Section, Skeleton, Stack, Text } from "../../design/primitives";
import { CONNECTION_STATE, type AppLink } from "../app-shell/AppShellView";
import { ErrorNotice } from "../settings/ErrorNotice";
import { SettingsPage } from "./SettingsPage";

// When something does not work: whether the server answers, and the facts to send to whoever helps.

/** The diagnostics as text: the versions, the server's name and address, and the connection. Each fact is picked by its
 * name, so nothing else a server says can be in it: no key, no pairing code, no text of a chat and no path. */
export function diagnosticsOf(version: VersionInfo, link: AppLink): string {
  return [
    `server name: ${link.serverName}`,
    `server address: ${link.host}`,
    `connection: ${CONNECTION_STATE[link.connection].word}`,
    `server version: ${version.version}`,
    `engine: ${version.engine}`,
    `python: ${version.python}`,
  ].join("\n");
}

export interface TroubleshootingPageProps {
  state: ScreenState<SettingsView>;
  link: AppLink;
  /** The connection is being checked now. */
  trying: boolean;
  /** The diagnostics are on the clipboard. */
  copied: boolean;
  onTry: () => void;
  onCopy: () => void;
  onRetry: () => void;
  onBack: () => void;
}

export function TroubleshootingPage({ state, link, trying, copied, onTry, onCopy, onRetry, onBack }: TroubleshootingPageProps) {
  const found = CONNECTION_STATE[trying ? "checking" : link.connection];
  return (
    <SettingsPage title="Troubleshooting" onBack={onBack}>
      <Section label="Connection">
        <Stack gap={3}>
          <GroupList label="Connection" rows={[{ id: "server", lead: <Dot tone={found.tone} label={found.word} bare />, title: link.serverName, second: found.word, meta: link.host, wrap: true }]} />
          {link.connection === "unreachable" && !trying ? (
            <Notice tone="warning" title="Three things to check">
              Is the computer on and awake? Is Vector Trading running there? Is this device on the same network or VPN?
            </Notice>
          ) : null}
          <Stack direction="row" wrap>
            <Button variant="secondary" icon="refresh" label="Check the connection" busy={trying} onPress={onTry} />
          </Stack>
        </Stack>
      </Section>
      <Section label="Diagnostics">
        {state.status === "loading" ? (
          <Skeleton label="Loading the diagnostics" shape="grouped" rows={2} slow={state.slow} />
        ) : !state.data ? (
          state.error ? <ErrorNotice title="The diagnostics did not load" error={state.error} onRetry={onRetry} /> : null
        ) : (
          <Stack gap={3}>
            <Text tone="muted">The versions, and the server&apos;s name, address and state, as text for whoever helps you. No key and no message is in it.</Text>
            <Stack direction="row" gap={3} align="center" wrap>
              <Button variant="secondary" icon="copy" label="Copy diagnostics" onPress={onCopy} />
              {copied ? (
                <Text tone="muted" announce>
                  Copied
                </Text>
              ) : null}
            </Stack>
          </Stack>
        )}
      </Section>
    </SettingsPage>
  );
}

import { useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { Computer } from "../../design/contract/computers";
import type { VersionInfo } from "../../design/contract/settings";
import { own } from "../../design/i18n";
import { Button, Dialog, Dot, GroupList, Notice, Parts, RowIcon, Section, Skeleton, Stack, Text } from "../../design/primitives";
import { COMPUTER_STATE, ROUTE_WORDS } from "../app-shell/computers";
import { useAppPrefs } from "../shared/appPrefs";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import { NOT_PAIRED } from "../shared/refresh";
import { SettingsPage } from "./SettingsPage";

// When something does not work: whether the computer answers and how it is reached, the facts to send to who helps, and the
// way back to how the app was when it was new.

export interface TroubleshootingPageProps {
  /** The versions of the computer, for the diagnostics. */
  state: ScreenState<VersionInfo>;
  /** The computer the app is on; null: none is paired. */
  computer: Computer | null;
  /** It is being tried now. */
  trying: boolean;
  /** The diagnostics are on the clipboard. */
  copied: boolean;
  onTry: () => void;
  onCopy: () => void;
  onRetry: () => void;
  onComputers: () => void;
  onBack: () => void;
}

export function TroubleshootingPage({ state, computer, trying, copied, onTry, onCopy, onRetry, onComputers, onBack }: TroubleshootingPageProps) {
  const { reset } = useAppPrefs();
  const now = useNow();
  const [asked, setAsked] = useState(false);
  const [done, setDone] = useState(false);
  const found = computer ? COMPUTER_STATE[trying ? "connecting" : computer.state] : null;
  const away = computer !== null && !trying && computer.state === "unreachable";
  return (
    <SettingsPage title="Troubleshooting" onBack={onBack}>
      <Section label="Connection">
        <Stack gap={3}>
          <GroupList
            label="Connection"
            rows={[
              computer && found
                ? {
                    id: computer.id,
                    lead: <Dot tone={found.tone} label={found.word} bare />,
                    title: own(computer.name),
                    second: <Parts items={[found.word, computer.route ? ROUTE_WORDS[computer.route] : null]} />,
                    meta: computer.last_seen ? `Last answered ${formatAgo(computer.last_seen, now)}` : null,
                    onPress: onComputers,
                    openLabel: "Open its page",
                  }
                : { id: "none", lead: <RowIcon name="laptop" />, title: "No computer is paired", second: "Pair one to use the app.", onPress: onComputers },
            ]}
          />
          {away ? (
            <Notice tone="warning" title="Three things to check">
              Is the computer on and awake? Is Vector Trading running there? Is this device on the same network or VPN?
            </Notice>
          ) : null}
          {computer && computer.state !== "revoked" ? (
            <Stack direction="row" wrap>
              <Button variant="secondary" icon="refresh" label="Check the connection" busy={trying} onPress={onTry} />
            </Stack>
          ) : null}
        </Stack>
      </Section>
      <Section label="Diagnostics">
        {state.status === "loading" ? (
          <Skeleton label="Loading the diagnostics" shape="grouped" rows={2} slow={state.slow} />
        ) : (
          <Stack gap={3}>
            {state.data || state.error?.code === NOT_PAIRED ? null : (
              // What this device knows by itself can be sent all the same: it is needed most when the computer does not answer.
              <Notice tone="danger" title="The diagnostics did not load" action={{ label: "Try again", onPress: onRetry }}>
                The computer did not say its versions. The copy has those of its last answer.
              </Notice>
            )}
            <Text tone="muted">The versions, the address and the id of this device, as text for whoever helps you. No key and no message is in it.</Text>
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
      <Section label="This device">
        <Stack gap={3}>
          <Text tone="muted">Puts the look, the tabs, the Feed cards, the agent view and new chats back to how they were when the app was new.</Text>
          {done ? (
            <Notice tone="success" title="Everything on this device is reset" />
          ) : null}
          <Stack direction="row" wrap>
            <Button variant="secondary" icon="refresh" label="Reset everything" popup="dialog" onPress={() => setAsked(true)} />
          </Stack>
        </Stack>
      </Section>
      {asked ? (
        <Dialog
          title="Reset everything on this device?"
          icon="refresh"
          onClose={() => setAsked(false)}
          actions={
            <>
              <Button variant="secondary" label="Cancel" onPress={() => setAsked(false)} />
              <Button
                variant="danger"
                label="Reset everything"
                onPress={() => {
                  reset();
                  setAsked(false);
                  setDone(true);
                }}
              />
            </>
          }
        >
          <Stack gap={2}>
            <Text>The look, the tabs, the Feed cards, the agent view and new chats go back to how they were when the app was new.</Text>
            <Text tone="muted">The language and the paired computers stay, with their agents, chats, schedules and accounts.</Text>
          </Stack>
        </Dialog>
      ) : null}
    </SettingsPage>
  );
}

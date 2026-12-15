import { useState } from "react";
import { Button, CopyCode, Notice, Skeleton, Stack, Text, TextField } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { useNow } from "../shared/clock";
import { clockText, secondsLeft } from "./change";
import { NO_TERMINAL } from "./model";
import { CODE_SECONDS, isCode, normalCode, NO_TERMINAL_TITLE, PAIR_GRANT, PAIR_TITLE, PAIR_WHERE, PAIR_WHY, pairingAt, triesLeft, type Pairing } from "./pairing";

// The pairing box of the change modal (PLG-45): it says that a code appears in the terminal where `vth serve` runs,
// takes the 8 characters and sends them once. The typed code is this box's input and nothing else: it is emptied when
// it is sent, and it is gone with the box on cancel, when the code expires (120 s) and after five wrong tries.

export interface PairingBoxProps {
  pairing: Pairing;
  /** The command line of the change, for a server that cannot show a code. */
  cli: string;
  copied: string | null;
  onCopy: (text: string) => void;
  /** Send the code the person typed. */
  onConfirm: (code: string) => void;
}

export function PairingBox({ pairing, cli, copied, onCopy, onConfirm }: PairingBoxProps) {
  const now = useNow();
  const shown = pairingAt(pairing, now);
  switch (shown.state) {
    case "asking":
      return <Skeleton label="Asking vth for a code" shape="text" rows={2} />;
    case "offered":
      return (
        <Stack gap={4}>
          <Notice tone="info" icon="terminal" title={PAIR_TITLE}>
            {PAIR_WHERE}
          </Notice>
          <Text tone="muted">{PAIR_WHY}</Text>
          <CodeEntry
            wrong={shown.wrong}
            left={triesLeft(shown)}
            checking={shown.checking}
            seconds={secondsLeft(shown, now)}
            onConfirm={onConfirm}
          />
          <Text size="sm" tone="muted">
            {PAIR_GRANT}
          </Text>
        </Stack>
      );
    case "expired":
      return (
        <Notice tone="warning" icon="clock" title="The code expired">
          {`A code is good for ${CODE_SECONDS / 60} minutes. Ask for a new one: it appears in the terminal where vth serve runs.`}
        </Notice>
      );
    case "locked":
      return (
        <Notice tone="danger" icon="lock" title="Five wrong codes: this code is void">
          Ask for a new code, and type the one the terminal shows.
        </Notice>
      );
    case "no_terminal":
      return (
        <Stack gap={3}>
          <Notice tone="warning" icon="terminal" title={NO_TERMINAL_TITLE}>
            {NO_TERMINAL}
          </Notice>
          <CopyCode label="Install command" value={cli} wrap copied={copied === cli} onCopy={() => onCopy(cli)} />
        </Stack>
      );
    case "failed":
      return <ErrorNotice title="No code was shown" error={shown.error} />;
  }
}

/** The field and its button. What is typed lives here only, and is emptied the moment it is sent. */
function CodeEntry({ wrong, left, checking, seconds, onConfirm }: { wrong: number; left: number; checking: boolean; seconds: number; onConfirm: (code: string) => void }) {
  const [typed, setTyped] = useState("");
  const send = () => {
    const code = normalCode(typed);
    setTyped("");
    onConfirm(code);
  };
  return (
    <Stack gap={2} align="start">
      <TextField
        label="Code from the terminal"
        value={typed}
        onChange={setTyped}
        hint={`The code is good for ${clockText(seconds)}`}
        error={wrong > 0 ? `That is not the code the terminal shows. ${left === 1 ? "1 try left" : `${left} tries left`}.` : undefined}
        mono
        large
        disabled={checking}
        autoComplete="off"
        maxLength={12}
      />
      <Button label="Pair this page" icon="link" busy={checking} disabled={!isCode(typed)} onPress={send} />
    </Stack>
  );
}

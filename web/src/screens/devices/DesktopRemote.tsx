import { useState } from "react";
import type { DesktopPairRequest, DesktopRemote as RemoteState } from "../../api/devices";
import { Button, Card, Grid, KeyValue, Notice, Stack, Text, TextField } from "../../design/primitives";
import { toErrorView } from "../shared/resource";
import { formatDate } from "../shared/format";
import { groupedFingerprint } from "../workers/addWorker";
import { Fingerprint } from "../workers/parts";
import { EMPTY_FORM, formProblems, formReady, formatCode, plainHttp, requestOf, type PairForm } from "./desktopRemote";

// "This app as a remote" on the desktop app's Devices screen (DIST-07): pair this app with a main, see which main it
// works for, and unpair. Paired, every command of the app runs on that main as a device of the scope operator. The
// desktop app never hosts a main in version 1.

export interface DesktopRemoteApi {
  status(): Promise<RemoteState>;
  pair(request: DesktopPairRequest): Promise<RemoteState>;
  unpair(): Promise<{ unpaired: boolean; main_confirmed: boolean | null }>;
}

export interface DesktopRemoteCardProps {
  api: Pick<DesktopRemoteApi, "pair" | "unpair">;
  /** What the app said of its pairing, read by the page. */
  state: RemoteState;
  /** The pairing changed: the app now talks to another place. */
  onChanged: (state: RemoteState) => void;
}

/** The app answers a refusal with its own sentence (a string); anything else is read as the CLI's error. */
function messageOf(failure: unknown): string {
  if (typeof failure === "string") {
    return failure;
  }
  return failure instanceof Error && !("view" in failure) ? failure.message : toErrorView(failure).message;
}

const UNPAIRED: RemoteState = { paired: false, url: null, fingerprint: null, device_id: null, scope: null, main_name: null, main_version: null, paired_at: null };

export function DesktopRemoteCard({ api, state, onChanged }: DesktopRemoteCardProps) {
  const [form, setForm] = useState<PairForm>(EMPTY_FORM);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const pair = () => {
    if (!formReady(form)) {
      setForm({ ...form, tried: true });
      return;
    }
    setBusy(true);
    setError(null);
    api.pair(requestOf(form)).then(
      (paired) => {
        setBusy(false);
        setForm(EMPTY_FORM);
        onChanged(paired);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(messageOf(failure));
      },
    );
  };
  const unpair = () => {
    setBusy(true);
    setError(null);
    api.unpair().then(
      (answer) => {
        setBusy(false);
        setNote(answer.main_confirmed === false ? "The main did not answer: this app forgot its token anyway. Revoke the device at the main's console too." : null);
        onChanged(UNPAIRED);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(messageOf(failure));
      },
    );
  };

  return state.paired ? <PairedCard state={state} busy={busy} error={error} onUnpair={unpair} /> : <PairCard form={form} busy={busy} error={error} note={note} onForm={setForm} onPair={pair} />;
}

function PairedCard({ state, busy, error, onUnpair }: { state: RemoteState; busy: boolean; error: string | null; onUnpair: () => void }) {
  const main = state.main_name ?? "the main";
  return (
    <Card title="This app as a remote" actions={<Button variant="danger" icon="close" label="Unpair" busy={busy} onPress={onUnpair} />}>
      <Stack gap={3}>
        <Text>{`Every command of this app runs on ${main}, as a device of the scope operator. Live trading, accounts, keys and devices stay at ${main}'s own console.`}</Text>
        <KeyValue
          items={[
            { label: "Main", value: main },
            { label: "Address", value: state.url ?? "", mono: true },
            { label: "Version", value: state.main_version ?? "", mono: true },
            { label: "Device id", value: state.device_id ?? "", mono: true },
            { label: "Paired", value: state.paired_at ? formatDate(new Date(state.paired_at * 1000).toISOString()) : "" },
          ]}
        />
        {state.fingerprint ? <Fingerprint label={`Pinned fingerprint of ${main}'s certificate`} value={groupedFingerprint(state.fingerprint)} /> : null}
        {error ? <Notice tone="danger" title="Unpair did not work">{error}</Notice> : null}
      </Stack>
    </Card>
  );
}

interface PairCardProps {
  form: PairForm;
  busy: boolean;
  error: string | null;
  note: string | null;
  onForm: (form: PairForm) => void;
  onPair: () => void;
}

function PairCard({ form, busy, error, note, onForm, onPair }: PairCardProps) {
  const problems = form.tried ? formProblems(form) : { address: null, fingerprint: null, code: null, name: null };
  const set = (patch: Partial<PairForm>) => onForm({ ...form, ...patch });
  return (
    <Card title="Pair with a main" actions={<Button icon="link" label="Pair" busy={busy} onPress={onPair} />}>
      <Stack gap={3}>
        <Text>
          This app runs vth on this computer. Paired with a main, it runs every command there instead, as a remote. At the main's own console, open Devices,
          choose Pair a new device and then Desktop app: it shows the address, the fingerprint and a code.
        </Text>
        {note ? <Notice tone="warning" title="Unpaired">{note}</Notice> : null}
        <Grid min={260} gap={3}>
          <TextField label="Main's address" value={form.address} onChange={(text) => set({ address: text })} mono placeholder="https://100.101.102.103:8765" inputMode="url" autoComplete="off" error={problems.address ?? undefined} />
          <TextField label="Pairing code" value={form.code} onChange={(text) => set({ code: formatCode(text) })} mono hint="ABCD-EFGH, single use" autoComplete="one-time-code" maxLength={9} error={problems.code ?? undefined} />
        </Grid>
        <TextField
          label="Fingerprint of the main's certificate"
          value={form.fingerprint}
          onChange={(text) => set({ fingerprint: text })}
          mono
          hint={plainHttp(form.address) ? "Not needed for a main on this computer over http" : "64 hex digits, as the main shows them; colons may stay"}
          autoComplete="off"
          maxLength={95}
          error={problems.fingerprint ?? undefined}
        />
        <TextField label="Name of this computer" value={form.name} onChange={(text) => set({ name: text })} hint="The main lists this computer by it" autoComplete="off" maxLength={64} error={problems.name ?? undefined} />
        <Text size="sm" tone="muted">
          The app trusts only a main whose certificate has this fingerprint, and keeps the main's token in its own settings folder: no page ever sees it.
        </Text>
        {error ? <Notice tone="danger" title="Not paired">{error}</Notice> : null}
      </Stack>
    </Card>
  );
}

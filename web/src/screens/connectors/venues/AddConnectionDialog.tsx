import type { ReactNode } from "react";
import { Badge, Button, Dialog, Grid, KeyValue, Notice, Segmented, Select, Stack, Stepper, Text, TextField, type StepperStep } from "../../../design/primitives";
import { OtpStep, useSecond } from "../OtpStep";
import { canVerify } from "../otp";
import { modeFor, type ConnectionMode, type ConnectorVenue } from "./api";
import { canAdd, fieldsOf, modesOf, patternProblem, type AddConnection } from "./addConnection";
import { FieldInput } from "./FieldInput";
import { KIND_WORD, SOURCE_WORD } from "./venues";

// The Add connection dialog: a venue first, then the form its connector declares, from its schema. Steps on top:
// Credentials, Confirm (a code, for the venues that ask for one) and Done. A venue whose package is missing lists no field:
// it says to install the package first. Test checks the credentials with the venue and keeps nothing.

export interface AddConnectionDialogProps {
  add: AddConnection;
  venues: readonly ConnectorVenue[];
  onVenue: (venue: string) => void;
  onName: (value: string) => void;
  onMode: (mode: ConnectionMode) => void;
  onValue: (field: string, value: string) => void;
  onTest: () => void;
  onSave: () => void;
  onWay: (way: string) => void;
  onCode: (value: string) => void;
  onResend: () => void;
  onVerify: () => void;
  onRemoveDraft: (draft: string) => void;
  onInstall: (venue: ConnectorVenue) => void;
  onOpenAccount: (key: string) => void;
  onClose: () => void;
  /** The connectors to install in place, while no venue is chosen or the chosen one is not installed (UX11-19). */
  installs?: ReactNode | undefined;
}

function stepsOf(add: AddConnection, asks: boolean): StepperStep[] {
  const at = add.step;
  return [
    { id: "credentials", label: "Credentials", state: at === "credentials" ? "current" : "done" },
    { id: "challenge", label: "Confirm", state: !asks ? "skipped" : at === "credentials" ? "todo" : at === "challenge" ? "current" : "done" },
    { id: "complete", label: "Done", state: at === "complete" ? "done" : "todo" },
  ];
}

/** The drafts of a test that could not be removed, each with its own Delete. */
function DraftsLeft({ drafts, onRemove }: { drafts: readonly string[]; onRemove: (draft: string) => void }) {
  return (
    <>
      {drafts.map((draft) => (
        <Notice key={draft} tone="warning" title={`Draft left: ${draft}`} action={{ label: "Delete it", onPress: () => onRemove(draft), variant: "secondary" }}>
          The test could not remove the account it made to check the credentials. Delete it here or with connectors remove.
        </Notice>
      ))}
    </>
  );
}

function Done({ props, stepper, venue }: { props: AddConnectionDialogProps; stepper: ReactNode; venue: ConnectorVenue | undefined }) {
  const { add, onClose } = props;
  const account = add.account;
  if (!account) {
    return null;
  }
  return (
    <Dialog
      title="Connection added"
      icon="plug"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" label="Close" onPress={onClose} />
          <Button variant="primary" icon="arrowRight" label="Open account" onPress={() => props.onOpenAccount(account.key)} />
        </>
      }
    >
      <Stack gap={3}>
        {stepper}
        {add.signIn ? (
          <Notice tone="warning" title={`${account.key} was saved, but the venue refused the sign-in`}>
            {`${add.signIn} Connect it again from its account page once the cause is fixed.`}
          </Notice>
        ) : (
          <Notice tone="success" title={`${account.key} is connected`}>
            {`It is listed with the accounts. ${account.environment === "LIVE" ? "It is a live account: real money. Trading starts off; enable it on the account page." : "It is a test account: test money."}`}
          </Notice>
        )}
        <KeyValue
          columns="auto"
          items={[
            { label: "Venue", value: venue?.name ?? account.connector },
            { label: "Name", value: account.key, mono: true },
            { label: "Kind", value: account.environment === "LIVE" ? "Live, real money" : "Sandbox, test money" },
          ]}
        />
        <DraftsLeft drafts={add.left} onRemove={props.onRemoveDraft} />
      </Stack>
    </Dialog>
  );
}

export function AddConnectionDialog(props: AddConnectionDialogProps) {
  const { add, venues, onClose } = props;
  const now = useSecond();
  const venue = venues.find((item) => item.id === add.venue);
  const mode = modeFor(venue, add.mode);
  const asks = mode?.asks ?? false;
  const stepper = <Stepper label="Steps of a new connection" steps={stepsOf(add, asks)} />;

  if (add.step === "complete" && add.account) {
    return <Done props={props} stepper={stepper} venue={venue} />;
  }

  if (add.step === "challenge" && add.code) {
    const entry = add.code;
    return (
      <Dialog
        title={`Confirm ${add.key ?? add.name}`}
        icon="shield"
        onClose={onClose}
        dismissible={entry.busy === null}
        actions={
          <>
            <Button variant="secondary" label="Later" disabled={entry.busy !== null} onPress={onClose} />
            <Button variant="primary" icon="check" label="Verify" busy={entry.busy === "verify"} disabled={!canVerify(entry, now)} onPress={props.onVerify} />
          </>
        }
      >
        <Stack gap={3}>
          {stepper}
          <Text size="sm" tone="muted">{`${add.key ?? add.name} is saved. It signs in once the code is verified; Later leaves it to Connect on its account page.`}</Text>
          <OtpStep entry={entry} subject={venue?.name ?? add.venue} onWay={props.onWay} onCode={props.onCode} onResend={props.onResend} />
        </Stack>
      </Dialog>
    );
  }

  const problem = (field: string) => add.problems.find((item) => item.field === field)?.message;
  const fields = fieldsOf(venue, add.mode);
  const known = new Set(["name", ...fields.map((item) => item.name)]);
  const unplaced = add.problems.filter((item) => !known.has(item.field));
  const disabled = add.busy !== null;
  const installable = venue !== undefined && !canAdd(venue);
  const modes = modesOf(venue);
  const ready = venue !== undefined && mode !== null;
  return (
    <Dialog
      title={venue ? `Add a connection to ${venue.name}` : "Add connection"}
      icon="plug"
      onClose={onClose}
      // A test can be left: its draft is removed when it ends. A save on its way cannot be taken back.
      dismissible={add.busy !== "save"}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={add.busy === "save"} onPress={onClose} />
          <Button variant="secondary" icon="zap" label="Test" busy={add.busy === "test"} disabled={disabled || !ready} onPress={props.onTest} />
          <Button variant="primary" label="Save" busy={add.busy === "save"} disabled={disabled || !ready} onPress={props.onSave} />
        </>
      }
    >
      <Stack gap={3}>
        {stepper}
        {add.refusal ? (
          <Notice tone="danger" title={add.refusedOn === "test" ? "The test did not run" : "The connection was not saved"}>
            {add.problems.length > 0 ? `${add.refusal} Fix the fields marked below and try again.` : `${add.refusal} Nothing was kept. Try again.`}
          </Notice>
        ) : null}
        {unplaced.map((item) => (
          <Notice key={`${item.field}-${item.message}`} tone="danger" title={item.field === "venue" || item.field === "" ? "Venue" : item.field}>
            {item.message}
          </Notice>
        ))}
        <DraftsLeft drafts={add.left} onRemove={props.onRemoveDraft} />
        <Select
          label="Venue"
          value={add.venue}
          onChange={props.onVenue}
          disabled={disabled}
          placeholder="Choose a venue"
          searchable
          options={venues.map((item) => ({
            value: item.id,
            label: item.name,
            group: item.kind === "test" ? "Test connectors" : SOURCE_WORD[item.source],
            ...(canAdd(item) ? {} : { detail: "Install the package first" }),
          }))}
        />
        {venue ? (
          <Stack direction="row" gap={2} align="center" wrap>
            <Badge label={SOURCE_WORD[venue.source]} tone={venue.source === "official" ? "info" : "default"} icon={venue.source === "official" ? "shield" : "user"} />
            {venue.plugin ? <Text size="sm" tone="muted">{venue.plugin}</Text> : null}
            <Text size="sm" tone="muted">{KIND_WORD[venue.kind]}</Text>
          </Stack>
        ) : null}
        {venue && installable && !props.installs ? (
          <Notice tone="warning" title="Install the package first" action={{ label: "Install", onPress: () => props.onInstall(venue), variant: "secondary" }}>
            {`${venue.detail ?? `${venue.name} is not installed.`} It lists no fields until it is.`}
          </Notice>
        ) : null}
        {venue && installable && props.installs ? <Text tone="muted">{`${venue.detail ?? `${venue.name} is not installed.`} It lists no fields until it is.`}</Text> : null}
        {!venue || installable ? props.installs : null}
        {venue && !installable ? (
          <>
            <Grid min={240} gap={3}>
              <TextField label="Account name" value={add.name} onChange={props.onName} mono disabled={disabled} error={problem("name")} hint="Letters, digits, . - and _." />
              <Stack gap={1}>
                <Text weight="medium">Account kind</Text>
                {modes.length > 1 ? (
                  <Segmented
                    label="Account kind"
                    value={add.mode}
                    onChange={(value) => props.onMode(value === "live" ? "live" : "test")}
                    options={[
                      { value: "test", label: venue.test_mode ?? "Sandbox" },
                      { value: "live", label: "Live" },
                    ]}
                  />
                ) : null}
                <Text size="sm" tone="muted">
                  {add.mode === "live"
                    ? modes.length > 1
                      ? "Real money. Trading starts off; enable it on the account page."
                      : "Live only: this venue has no test environment. Real money; trading starts off."
                    : venue.kind === "test"
                      ? "Test money, and no network. The connector decides it."
                      : modes.length > 1
                        ? "Test money, on the venue's test environment."
                        : `Test money only: the live package is not installed. ${venue.detail ?? ""}`.trim()}
                </Text>
              </Stack>
            </Grid>
            {fields.length > 0 ? (
              <Grid min={240} gap={3}>
                {fields.map((item) => (
                  <FieldInput
                    key={`${venue.id}-${add.mode}-${item.name}`}
                    field={item}
                    value={add.values[item.name] ?? ""}
                    error={problem(item.name) ?? patternProblem(item, add.values[item.name] ?? "")}
                    disabled={disabled}
                    onChange={(value) => props.onValue(item.name, value)}
                  />
                ))}
              </Grid>
            ) : (
              <Text size="sm" tone="muted">This connector asks for no field here: its steps come at sign-in.</Text>
            )}
            {fields.some((item) => item.secret) ? <Text size="sm" tone="muted">Secrets are stored on the PC and are never shown again.</Text> : null}
            {asks ? <Text size="sm" tone="muted">This venue asks for a code before the connection is complete.</Text> : null}
            <Text size="sm" tone="muted">Test signs in to the venue with these values and keeps nothing.</Text>
            {add.test ? (
              <Notice tone={add.test.ok ? "success" : "danger"} title={add.test.ok ? "The test passed" : "The test failed"}>
                {add.test.message}
              </Notice>
            ) : null}
          </>
        ) : null}
      </Stack>
    </Dialog>
  );
}

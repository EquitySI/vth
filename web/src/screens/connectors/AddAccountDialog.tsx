import type { ConnectorField, ConnectorInfo, VenueRow } from "../../design/contract/connectors";
import {
  Button,
  ChoiceGroups,
  Dialog,
  Grid,
  Notice,
  SecretField,
  Select,
  Skeleton,
  Stack,
  Text,
  TextField,
  type ChoiceOption,
} from "../../design/primitives";
import { ModeBadge } from "./badges";
import type { AddForm } from "./screen";

// The Add account dialog (PC, Spec 16 section 18.18): the venue, then its connectors in two groups,
// Sandbox (test money) and Live (real money), a live connector that is not installed shown off with its
// install step. There is no choice of environment: the connector decides it. The fields are the
// connector's own (`connectors show`): IBKR's four have no secret, Bitget asks a passphrase, HTX names
// its keys Access key and Secret key.

export interface AddAccountDialogProps {
  form: AddForm;
  connectors: readonly ConnectorInfo[];
  venues: readonly VenueRow[];
  onVenue: (venue: string) => void;
  onSelect: (connector: string) => void;
  onAccount: (value: string) => void;
  onValue: (name: string, value: string) => void;
  onConfirm: () => void;
  onClose: () => void;
}

export const INSTALL_STEP = "Install the connector package at the PC's terminal";

function optionOf(connector: ConnectorInfo): ChoiceOption {
  const label = connector.kind === "live" ? "Live connector" : connector.kind === "test" ? "Test connector" : "Sandbox connector";
  return connector.installed
    ? { value: connector.id, label: `${label}: ${connector.id}` }
    : { value: connector.id, label: `${label}: ${connector.id}`, detail: INSTALL_STEP, disabled: true };
}

function FieldInput({ field, value, error, disabled, onChange }: { field: ConnectorField; value: string; error: string | undefined; disabled: boolean; onChange: (value: string) => void }) {
  return field.secret ? (
    <SecretField label={field.label} value={value} onChange={onChange} hint={field.help || undefined} error={error} disabled={disabled} placeholder={field.placeholder || undefined} />
  ) : (
    <TextField label={field.label} value={value} onChange={onChange} hint={field.help || undefined} error={error} disabled={disabled} placeholder={field.placeholder || undefined} mono />
  );
}

export function AddAccountDialog({ form, connectors, venues, onVenue, onSelect, onAccount, onValue, onConfirm, onClose }: AddAccountDialogProps) {
  const problem = (field: string) => form.problems.find((item) => item.field === field)?.message;
  const row = venues.find((item) => item.venue === form.venue);
  const ofVenue = connectors.filter((connector) => connector.venue === form.venue);
  const chosen = connectors.find((connector) => connector.id === form.connector);
  const known = new Set(["connector", "account", ...(form.form?.fields.map((field) => field.name) ?? [])]);
  const unplaced = form.problems.filter((item) => !known.has(item.field));
  const sandbox = ofVenue.filter((connector) => connector.kind === "sandbox");
  const live = ofVenue.filter((connector) => connector.kind === "live");
  const test = ofVenue.filter((connector) => connector.kind === "test");
  // The bundled test connectors (`fake`, `fake-otp`) belong to no venue of the table: each is a choice of its own.
  const listed = new Set(venues.map((item) => item.venue));
  const testVenues = [...new Set(connectors.filter((connector) => connector.kind === "test" && !listed.has(connector.venue)).map((connector) => connector.venue))];
  return (
    <Dialog
      title="Add account"
      icon="plug"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={form.busy} onPress={onClose} />
          <Button variant="primary" label={form.busy ? "Adding..." : "Add account"} busy={form.busy} disabled={form.busy} onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        {form.refusal ? (
          <Notice tone="danger" title="The account was not added">
            {form.problems.length > 0
              ? `${form.refusal}. Fix the fields marked below and try again.`
              : `${form.refusal} Nothing was created. Try again.`}
          </Notice>
        ) : null}
        {unplaced.map((item) => (
          <Notice key={`${item.field}-${item.message}`} tone="danger" title={item.field}>
            {item.message}
          </Notice>
        ))}
        <Select
          label="Venue"
          value={form.venue}
          onChange={onVenue}
          disabled={form.busy}
          options={[
            ...venues.map((item) => {
              const usable = connectors.some((connector) => connector.venue === item.venue && connector.installed);
              return { value: item.venue, label: `${item.name}, ${item.region}`, ...(usable ? {} : { disabled: true, detail: item.state === "planned" ? "Planned" : INSTALL_STEP }) };
            }),
            ...testVenues.map((venue) => ({ value: venue, label: `${connectors.find((connector) => connector.venue === venue)?.name ?? venue}, test connector` })),
          ]}
        />
        <ChoiceGroups
          label="Connector"
          value={form.connector}
          onChange={onSelect}
          error={problem("connector")}
          groups={[
            {
              label: "Sandbox (test money)",
              hint: row && row.sandbox === null ? "No test environment: live only" : undefined,
              options: sandbox.map(optionOf),
            },
            { label: "Live (real money)", options: live.map(optionOf) },
            ...(test.length > 0 ? [{ label: "Test (no network, no money)", options: test.map(optionOf) }] : []),
          ]}
        />
        {chosen ? (
          <Stack direction="row" gap={2} align="center" wrap>
            <Text size="sm" tone="muted">This account will be</Text>
            <ModeBadge environment={chosen.kind === "live" ? "LIVE" : "SANDBOX"} />
            <Text size="sm" tone="muted">
              {chosen.kind === "live" ? "Real money. The connector decides it. Trading starts off; enable it at the PC." : chosen.kind === "test" ? "Test money, and no network. The connector decides it." : "Test money. The connector decides it."}
            </Text>
          </Stack>
        ) : null}
        <TextField
          label="Account name"
          value={form.account}
          onChange={onAccount}
          placeholder="main"
          mono
          hint={`Letters, digits, - and _. The account's key is ${chosen ? chosen.id : "connector"}:${form.account.trim() || "name"}.`}
          error={problem("account")}
          disabled={form.busy}
        />
        {form.form === null ? (
          chosen ? <Skeleton label={`Loading the fields of ${chosen.name}`} shape="rows" rows={2} /> : null
        ) : (
          <>
            <Grid min={220} gap={3}>
              {form.form.fields.map((field) => (
                <FieldInput
                  key={`${form.connector}-${field.name}`}
                  field={field}
                  value={form.values[field.name] ?? ""}
                  error={problem(field.name)}
                  disabled={form.busy}
                  onChange={(value) => onValue(field.name, value)}
                />
              ))}
            </Grid>
            {form.form.note ? (
              <Notice tone="info" title={form.form.fields.some((field) => field.secret) ? "About the secrets" : "No secret is asked for"} icon="shield">
                {form.form.note}
              </Notice>
            ) : form.form.fields.some((field) => field.secret) ? (
              <Text size="sm" tone="muted">Secrets are stored encrypted on the PC and are never shown again.</Text>
            ) : null}
          </>
        )}
      </Stack>
    </Dialog>
  );
}

import type { ConnectionsView, CreatedKey, ExportKeyRow, KeyUse } from "../../design/contract/connections";
import {
  Badge,
  Button,
  Checkbox,
  CopyCode,
  Dialog,
  KeyValue,
  Notice,
  Select,
  Skeleton,
  Stack,
  CellText,
  DataTable,
  type DataColumn,
  Text,
  TextField,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatDate } from "../shared/format";
import type { ConnectionsActions } from "./ConnectionsActions";
import {
  EXPIRY_OPTIONS,
  KEY_SHOWN_ONCE,
  TOPICS,
  TOPIC_TITLE,
  activeGrants,
  formProblems,
  grantsOfKey,
  keyCounts,
  takenNames,
  untilText,
  type ConnectionsUi,
  type CreatedUi,
  type Dialog as DialogState,
} from "./connections";

// The questions and the one-time key of Connections: make a key, copy it once, and the four revokes that each
// say what stops and what does not before they act (Spec 38 sections 2.2 and 7.4.7).

export function Dialogs({ data, ui, actions }: { data: ConnectionsView; ui: ConnectionsUi; actions: ConnectionsActions }) {
  const { dialog, created } = ui;
  return (
    <>
      {dialog ? <Ask data={data} dialog={dialog} actions={actions} /> : null}
      {created ? <CreatedDialog created={created} actions={actions} /> : null}
    </>
  );
}

function Ask({ data, dialog, actions }: { data: ConnectionsView; dialog: DialogState; actions: ConnectionsActions }) {
  switch (dialog.kind) {
    case "create":
      return <CreateDialog data={data} dialog={dialog} actions={actions} />;
    case "clients": {
      const key = data.keys.find((candidate) => candidate.id === dialog.id);
      return key ? <ClientsDialog data={data} keyRow={key} dialog={dialog} actions={actions} /> : null;
    }
    case "revoke-key": {
      const key = data.keys.find((candidate) => candidate.id === dialog.id);
      return key ? <RevokeKeyDialog data={data} keyRow={key} busy={dialog.busy} actions={actions} /> : null;
    }
    case "revoke-keys":
      return <RevokeKeysDialog data={data} busy={dialog.busy} actions={actions} />;
    case "revoke-grant": {
      const grant = data.grants.find((candidate) => candidate.id === dialog.id);
      return grant ? <RevokeGrantDialog data={data} grantId={grant.id} busy={dialog.busy} actions={actions} /> : null;
    }
    case "revoke-grants":
      return <RevokeGrantsDialog data={data} busy={dialog.busy} actions={actions} />;
  }
}

// ----------------------------------------------------------------------------------------------- make a key

function CreateDialog({
  data,
  dialog,
  actions,
}: {
  data: ConnectionsView;
  dialog: Extract<DialogState, { kind: "create" }>;
  actions: ConnectionsActions;
}) {
  const { form, busy } = dialog;
  const problems = form.tried ? formProblems(form, takenNames(data.keys)) : {};
  return (
    <Dialog
      title="Create an export key"
      icon="key"
      onClose={actions.onCloseDialog}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={busy} onPress={actions.onCloseDialog} />
          <Button variant="primary" label="Create key" busy={busy} onPress={actions.onSubmit} />
        </>
      }
    >
      <Stack gap={4}>
        <TextField
          label="Name"
          value={form.name}
          disabled={busy}
          maxLength={64}
          placeholder="dashboard"
          hint="Name the program that will use it. 1 to 64 letters, digits, spaces, dots, dashes or underscores."
          error={problems.name}
          onChange={(name) => actions.onForm({ name })}
        />
        <Stack gap={2}>
          <Text weight="medium">Topics</Text>
          {TOPICS.map((topic) => (
            <Checkbox
              key={topic.id}
              label={topic.title}
              hint={topic.detail}
              checked={form.topics.includes(topic.id)}
              disabled={busy}
              onChange={() => actions.onToggleTopic(topic.id)}
            />
          ))}
          {problems.topics ? <Text tone="danger">{problems.topics}</Text> : null}
        </Stack>
        <TextField
          label="Allowed web origins (optional)"
          value={form.origins}
          disabled={busy}
          mono
          placeholder="scheme://host:port"
          hint="A web page can use the key only from an origin listed here: scheme://host:port, no path, separated by commas or spaces. Leave it empty to refuse every page."
          error={problems.origins}
          onChange={(origins) => actions.onForm({ origins })}
        />
        <Select
          label="Expires"
          value={form.expires}
          options={EXPIRY_OPTIONS}
          disabled={busy}
          hint="A key that expires is safer. Expiry cannot be changed later."
          onChange={(expires) => actions.onForm({ expires })}
        />
        <Text size="sm" tone="muted">
          A key is read-only. It cannot be edited later: to change its topics, origins or expiry, create a new key and
          revoke this one.
        </Text>
        {dialog.problem ? (
          <Notice tone="danger" title="The key was not created">
            {dialog.problem}
          </Notice>
        ) : null}
      </Stack>
    </Dialog>
  );
}

// ----------------------------------------------------------------------------------------- the key, once

function mcpText(key: CreatedKey): string {
  return JSON.stringify(key.mcp_config, null, 2);
}

function CreatedDialog({ created, actions }: { created: CreatedUi; actions: ConnectionsActions }) {
  const { key } = created;
  const copiedKey = created.copied.includes("key");
  const now = useNow();
  return (
    <Dialog
      title={`Export key ${key.name}`}
      icon="key"
      onClose={actions.onDoneCreated}
      actions={
        created.closing ? (
          <>
            <Button variant="secondary" label="Go back" onPress={actions.onBackCreated} />
            <Button variant="danger" label="Close without copying" onPress={actions.onCloseCreated} />
          </>
        ) : (
          <Button variant="primary" label="Done" onPress={actions.onDoneCreated} />
        )
      }
    >
      <Stack gap={4}>
        <Notice tone="warning" icon="lock" title="Copy this key now">
          {`${KEY_SHOWN_ONCE} If you lose it, revoke it and create another.`}
        </Notice>
        {created.closing ? (
          <Notice tone="danger" title="You have not copied the key">
            If you close now it is gone for good. Go back to copy it, or close and make another key.
          </Notice>
        ) : null}
        <CopyCode
          label="Export key"
          value={key.key}
          wrap
          copied={copiedKey}
          onCopy={() => actions.onCopyCreated("key", key.key)}
        />
        <KeyValue
          columns={1}
          items={[
            { label: "Name", value: key.name },
            { label: "Key id", value: key.id, mono: true },
            {
              label: "Topics",
              value: (
                <Stack direction="row" gap={1} wrap>
                  {key.topics.map((topic) => (
                    <Badge key={topic} quiet label={TOPIC_TITLE[topic]} />
                  ))}
                </Stack>
              ),
            },
            { label: "Web origins", value: key.origins.length === 0 ? "None: no web page can use it" : key.origins.join(", ") },
            { label: "Expires", value: key.expires_at ? `${formatDate(key.expires_at)}, ${untilText(key.expires_at, now)}` : "Never" },
            { label: "Stream address", value: key.urls.events, mono: true },
            { label: "MCP address", value: key.urls.mcp, mono: true },
          ]}
        />
        <Stack gap={2}>
          <Text weight="medium">Read the stream with curl</Text>
          <CopyCode
            label="curl command with the key"
            value={key.curl}
            wrap
            copied={created.copied.includes("curl")}
            onCopy={() => actions.onCopyCreated("curl", key.curl)}
          />
        </Stack>
        <Stack gap={2}>
          <Text weight="medium">Set up an MCP client</Text>
          <CopyCode
            label="MCP client settings with the key"
            value={mcpText(key)}
            wrap
            copied={created.copied.includes("mcp")}
            onCopy={() => actions.onCopyCreated("mcp", mcpText(key))}
          />
        </Stack>
        <Text size="sm" tone="muted">
          {`Every later view of this key shows only its last four characters, ${key.hint}.`}
        </Text>
      </Stack>
    </Dialog>
  );
}

// ------------------------------------------------------------------------------------------------ the revokes

function RevokeActions({ cancel, label, busy, actions }: { cancel: string; label: string; busy: boolean; actions: ConnectionsActions }) {
  return (
    <>
      <Button variant="secondary" label={cancel} disabled={busy} onPress={actions.onCloseDialog} />
      <Button variant="danger" label={label} busy={busy} onPress={actions.onConfirm} />
    </>
  );
}

function RevokeKeyDialog({
  data,
  keyRow,
  busy,
  actions,
}: {
  data: ConnectionsView;
  keyRow: ExportKeyRow;
  busy: boolean;
  actions: ConnectionsActions;
}) {
  const grants = activeGrants(grantsOfKey(data.grants, keyRow.id));
  return (
    <Dialog
      title={`Revoke ${keyRow.name}?`}
      tone="danger"
      icon="trash"
      onClose={actions.onCloseDialog}
      actions={<RevokeActions cancel="Cancel" label={`Revoke ${keyRow.name}`} busy={busy} actions={actions} />}
    >
      <Stack gap={2}>
        <Text>
          Every call with this key stops at once, reads and acting alike, and its open streams end within 2 s.
        </Text>
        {grants.length > 0 ? (
          <Text>
            {`It has ${grants.length === 1 ? "1 active grant" : `${grants.length} active grants`}: they stop with the key and their waiting proposals are voided.`}
          </Text>
        ) : null}
        <Text tone="muted">
          This cannot be undone. To give a program access again, create a new key.
        </Text>
      </Stack>
    </Dialog>
  );
}

function RevokeKeysDialog({ data, busy, actions }: { data: ConnectionsView; busy: boolean; actions: ConnectionsActions }) {
  const count = keyCounts(data.keys).active;
  return (
    <Dialog
      title={`Revoke all ${formatCount(count)} active keys?`}
      tone="danger"
      icon="trash"
      onClose={actions.onCloseDialog}
      actions={<RevokeActions cancel="Cancel" label="Revoke all keys" busy={busy} actions={actions} />}
    >
      <Stack gap={2}>
        <Text>
          Every program that uses an export key stops at once, and every open stream ends within 2 s. Their grants stop
          with them.
        </Text>
        <Text tone="muted">This cannot be undone. Each program needs a new key to read again.</Text>
      </Stack>
    </Dialog>
  );
}

function RevokeGrantDialog({
  data,
  grantId,
  busy,
  actions,
}: {
  data: ConnectionsView;
  grantId: string;
  busy: boolean;
  actions: ConnectionsActions;
}) {
  const grant = data.grants.find((candidate) => candidate.id === grantId);
  return (
    <Dialog
      title={`Revoke grant ${grantId}?`}
      tone="danger"
      icon="trash"
      onClose={actions.onCloseDialog}
      actions={<RevokeActions cancel="Cancel" label="Revoke grant" busy={busy} actions={actions} />}
    >
      <Stack gap={2}>
        <Text>
          {grant
            ? `${grant.key_name} can no longer propose orders on ${grant.account}. Its waiting proposals are voided, and a confirm in a terminal is refused from now on.`
            : "The key can no longer propose orders. Its waiting proposals are voided."}
        </Text>
        <Text tone="muted">
          It does not stop a proposal that is being confirmed right now, or an order that already rests at the venue.
          To act again, give the key a new grant in a terminal.
        </Text>
      </Stack>
    </Dialog>
  );
}

function RevokeGrantsDialog({ data, busy, actions }: { data: ConnectionsView; busy: boolean; actions: ConnectionsActions }) {
  const count = activeGrants(data.grants).length;
  return (
    <Dialog
      title={count === 1 ? "Revoke the 1 active grant?" : `Revoke all ${formatCount(count)} active grants?`}
      tone="danger"
      icon="halt"
      onClose={actions.onCloseDialog}
      actions={<RevokeActions cancel="Cancel" label="Revoke all grants" busy={busy} actions={actions} />}
    >
      <Stack gap={2}>
        <Text>
          This is the kill switch. Every acting call stops, every waiting proposal is voided and every later confirm is
          refused. The keys still read.
        </Text>
        <Text tone="muted">
          It does not stop a proposal that is being confirmed now, or orders that rest at the venue. When it ends, this
          page lists the orders that may still rest, each with the command that cancels it.
        </Text>
      </Stack>
    </Dialog>
  );
}

// -------------------------------------------------------------------------------------------- the clients

function usesColumns(now: Date): DataColumn<KeyUse>[] {
  return [
    { id: "address", label: "Address", priority: 1, width: 140, primary: true, render: (use) => <CellText mono>{use.ip}</CellText> },
    { id: "origin", label: "Origin", priority: 1, minWidth: 160, render: (use) => <CellText>{use.origin === "" ? "None" : use.origin}</CellText> },
    { id: "agent", label: "Program", priority: 3, minWidth: 160, render: (use) => <CellText>{use.user_agent}</CellText> },
    { id: "route", label: "Route", priority: 3, width: 160, render: (use) => <CellText mono>{use.route}</CellText> },
    { id: "last", label: "Last seen", priority: 1, width: 120, render: (use) => <CellText>{formatAgo(use.last_seen, now)}</CellText> },
    { id: "count", label: "Uses", align: "end", priority: 1, width: 80, render: (use) => <CellText number>{formatCount(use.count)}</CellText> },
  ];
}

function ClientsDialog({
  data,
  keyRow,
  dialog,
  actions,
}: {
  data: ConnectionsView;
  keyRow: ExportKeyRow;
  dialog: Extract<DialogState, { kind: "clients" }>;
  actions: ConnectionsActions;
}) {
  const now = useNow();
  const grants = grantsOfKey(data.grants, keyRow.id);
  return (
    <Dialog
      title={`Clients of ${keyRow.name}`}
      icon="globe"
      onClose={actions.onCloseDialog}
      actions={<Button variant="primary" label="Close" onPress={actions.onCloseDialog} />}
    >
      <Stack gap={4}>
        <KeyValue
          items={[
            { label: "Key id", value: keyRow.id, mono: true },
            { label: "Last four characters", value: keyRow.hint, mono: true },
            { label: "Created", value: formatDate(keyRow.created_at) },
            { label: "Web origins", value: keyRow.origins.length === 0 ? "None: no web page can use it" : keyRow.origins.join(", ") },
            { label: "Grants", value: grants.length === 0 ? "None" : grants.map((grant) => `${grant.id} on ${grant.account}`).join(", ") },
          ]}
        />
        {dialog.failed ? (
          <Notice tone="danger" title="The clients could not be read">
            {dialog.failed}
          </Notice>
        ) : keyRow.uses === null ? (
          <Skeleton label="Loading the clients" shape="rows" rows={3} />
        ) : keyRow.uses.length === 0 ? (
          <Text tone="muted">Nothing has used this key yet.</Text>
        ) : (
          <DataTable
            label={`Clients that used ${keyRow.name}`}
            columns={usesColumns(now)}
            rows={keyRow.uses}
            rowKey={(use) => `${use.ip}|${use.origin}|${use.user_agent}|${use.route}`}
            footer={{ total: keyRow.uses.length, noun: "clients" }}
          />
        )}
        <Text size="sm" tone="muted">
          The app cannot know who is behind a key, the real client behind a proxy or a VPN, whether a key was copied, or
          what a client does with the data. A program that is not a browser can write any Origin and program name.
        </Text>
      </Stack>
    </Dialog>
  );
}

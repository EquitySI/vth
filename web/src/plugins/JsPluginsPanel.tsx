import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { errorText } from "../api/cli";
import { jsInstallCommand, jsPluginAddress, type JsPluginItem } from "../api/plugins";
import { Badge, Button, Card, CopyCode, Heading, Notice, Skeleton, Stack, Text, TextField, useDevice } from "../design/primitives";
import { copyText } from "../screens/connections/copyText";
import { useJsPlugins } from "./useJsPlugins";

/** The "JS plugins" tab of the Plugins page (Spec 41 section 8.5): the command to copy and the installed list. The
 *  page installs nothing: a JS plugin is installed and removed only by a command typed on a terminal. */
export function JsPluginsPanel() {
  const plugins = useJsPlugins();
  const navigate = useNavigate();
  const open = (address: string) => navigate(address);
  // On a phone or tablet the tab only reads: the install command is typed on the PC.
  const readOnly = useDevice().platform !== "pc";
  return (
    <Stack gap={4}>
      <Notice tone="info" icon="terminal" title="JS plugins are installed in a terminal, not here">
        A JS plugin runs in a sandbox in this page and can read your datasets through the host API; it cannot place orders, read an account or reach this
        server. Read its manifest first: <b>connect</b> lists the only places it can talk to and <b>sends</b> says what leaves your browser.
      </Notice>
      {readOnly ? null : <InstallCommand />}
      <Stack gap={2}>
        <Stack direction="row" gap={2} align="center">
          <Heading level={3}>Installed JS plugins</Heading>
          <Button variant="secondary" icon="refresh" label="Refresh" busy={plugins.isFetching} onPress={() => void plugins.refetch()} />
        </Stack>
        {plugins.isPending ? (
          <Skeleton label="Loading the JS plugins" shape="rows" rows={3} />
        ) : plugins.isError ? (
          <Notice tone="danger" title="The JS plugins did not load" action={{ label: "Try again", onPress: () => void plugins.refetch() }}>
            {errorText(plugins.error)}
          </Notice>
        ) : plugins.data.length === 0 ? (
          <Text tone="muted">No JS plugin is installed. Copy the command above, run it in a terminal, then press Refresh.</Text>
        ) : (
          <Stack gap={2}>
            {plugins.data.map((item) => (
              <Row key={item.name} item={item} open={open} />
            ))}
          </Stack>
        )}
      </Stack>
    </Stack>
  );
}

function Row({ item, open }: { item: JsPluginItem; open: (address: string) => void }) {
  return (
    <Card
      title={item.title}
      actions={
        <Stack direction="row" gap={2} align="center" wrap>
          {item.status === "ok" ? <Badge label="Ready" tone="success" dot /> : <Badge label="Does not load" tone="danger" icon="alert" />}
          {item.status === "ok" ? <Button variant="secondary" label="Open" onPress={() => open(jsPluginAddress(item.name))} /> : null}
        </Stack>
      }
    >
      <Stack gap={2}>
        <Text variant="mono" size="sm">{`${item.name} ${item.version}${item.commit ? ` (${item.commit.slice(0, 12)})` : ""}`}</Text>
        {item.status === "ok" ? (
          <>
            <Text size="sm">{item.sends}</Text>
            <Stack direction="row" gap={2} wrap>
              {item.permissions.map((permission) => (
                <Badge key={permission} quiet label={permission} />
              ))}
              {item.connect.length === 0 ? <Badge quiet label="no network" /> : item.connect.map((origin) => <Badge key={origin} quiet label={`connect ${origin}`} />)}
            </Stack>
          </>
        ) : (
          <Text tone="muted">{item.error}</Text>
        )}
      </Stack>
    </Card>
  );
}

function InstallCommand() {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [folder, setFolder] = useState("");
  const [commit, setCommit] = useState("");
  const [copied, setCopied] = useState(false);
  const command = name !== "" && url !== "" ? jsInstallCommand(name, url, folder, commit) : null;
  return (
    <Card title="Install a JS plugin">
      <Stack gap={3}>
        <Stack direction="row" gap={3} wrap>
          <TextField label="Name" value={name} onChange={setName} placeholder="example-chart" mono />
          <TextField label="Repository URL" value={url} onChange={setUrl} placeholder="https://github.com/owner/repository" mono />
          <TextField label="Folder (default: the name)" value={folder} onChange={setFolder} placeholder="example-chart" mono />
          <TextField label="Commit (optional)" value={commit} onChange={setCommit} placeholder="40 hex characters" mono />
        </Stack>
        {command === null ? (
          <Text size="sm" tone="muted">
            {name === "" && url === "" ? "Fill in the name and the repository URL to get the command." : "A value is not valid: the name is lower case with hyphens, the URL is https, the commit is 40 hex characters."}
          </Text>
        ) : (
          <CopyCode
            label="Install command for a JS plugin"
            value={command}
            copied={copied}
            onCopy={() => {
              copyText(command);
              setCopied(true);
            }}
          />
        )}
      </Stack>
    </Card>
  );
}

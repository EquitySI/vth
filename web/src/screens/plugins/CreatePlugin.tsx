import type { PluginKind } from "../../api/plugins";
import { Badge, Button, Card, ChoiceGroups, CodeView, CopyCode, Notice, RowList, Stack, Text } from "../../design/primitives";
import { KIND_GROUPS, PLUGIN_COMMANDS, PLUGIN_RULES, TEMPLATE_HOLDS, TEMPLATE_TEXT, isKind, templateCommands, type PluginCommand } from "./createPlugin";
import { KIND_LABEL } from "./model";

// Create a plugin (UX-07e, FINAL-04-D): the choice of one of the five kinds, each with what its template holds, and the
// commands that start one. A page can also be written with Vite, React and TypeScript: what works today (build the dist
// folder, install it on this PC), what does not exist yet (each says so), the layout of the project, the commands with
// Copy, the rules as a checklist and the one warning that matters. A section of the Plugins page, PC only; nothing here
// runs a command.

export interface CreatePluginProps {
  /** The kind the section explains. */
  kind: PluginKind;
  onKind: (kind: PluginKind) => void;
  /** The text whose Copy was just pressed. */
  copied: string | null;
  onCopy: (text: string) => void;
  onClose: () => void;
}

const NOT_YET = <Badge label="Not available yet" tone="muted" icon="info" />;

export function CreatePlugin({ kind, onKind, copied, onCopy, onClose }: CreatePluginProps) {
  return (
    <Card title="Create a plugin" headingLevel={2} actions={<Button size="sm" variant="ghost" icon="close" label="Close" onPress={onClose} />}>
      <Stack gap={4}>
        <ChoiceGroups
          label="What will you create?"
          value={kind}
          onChange={(value) => {
            if (isKind(value)) {
              onKind(value);
            }
          }}
          groups={KIND_GROUPS.map((group) => ({
            label: group.label,
            options: group.kinds.map((option) => ({ value: option, label: KIND_LABEL[option], detail: TEMPLATE_HOLDS[option] })),
          }))}
        />
        <Card title="Start from the template" headingLevel={3} padding={3} tone="raised">
          <Stack gap={3}>
            <Stack gap={1}>
              <Stack direction="row" gap={2} align="center" wrap>
                <Text weight="medium">A vth command that creates a plugin</Text>
                {NOT_YET}
              </Stack>
              <Text size="sm" tone="muted">
                Until there is one, run these in a terminal, in your copy of the community repository. Your login is your GitHub login in lower case.
              </Text>
            </Stack>
            <Commands commands={templateCommands(kind)} copied={copied} onCopy={onCopy} />
          </Stack>
        </Card>
        {kind === "page" ? <PageWithVite copied={copied} onCopy={onCopy} /> : null}
      </Stack>
    </Card>
  );
}

function Commands({ commands, copied, onCopy }: { commands: readonly PluginCommand[] } & Pick<CreatePluginProps, "copied" | "onCopy">) {
  return commands.map((command) => (
    <Stack key={command.id} gap={1}>
      <Text weight="medium">{command.label}</Text>
      <CopyCode label={command.label} value={command.command} wrap copied={copied === command.command} onCopy={() => onCopy(command.command)} />
    </Stack>
  ));
}

function PageWithVite({ copied, onCopy }: Pick<CreatePluginProps, "copied" | "onCopy">) {
  return (
    <>
      <Text tone="muted">
        You can also write the page with Vite, React and TypeScript: vth runs the dist folder it builds in a sandbox. Install it by its id, your login and the page's name: your-login/my-page.
      </Text>
      <Card title="What is possible" headingLevel={3} padding={3} tone="raised">
        <RowList
          label="What is possible"
          items={[
            {
              id: "local",
              primary: "Install a build on this PC",
              secondary: "Build the dist folder and install it from there. It gets its own tab in the left bar.",
              trailing: <Badge label="Works today" tone="success" icon="check" />,
            },
            {
              id: "template",
              primary: "Start from a Vite template project",
              secondary: "A ready project with the manifest, the build setup and the types of the vth object. Until it exists, write the files below by hand.",
              trailing: NOT_YET,
            },
            {
              id: "publish",
              primary: "Publish from this page",
              secondary: "Share a page so anyone can install it from the Marketplace. Until it exists, open a pull request on the community repository.",
              trailing: NOT_YET,
            },
          ]}
        />
      </Card>
      <Card title="The project layout" headingLevel={3} padding={3} tone="raised" actions={NOT_YET}>
        <Stack gap={2}>
          <Text size="sm" tone="muted">
            The files a Vite project of a page holds. The layout is fixed; the template that writes it for you does not exist yet.
          </Text>
          <CodeView label="Project layout of a page" code={TEMPLATE_TEXT} plain />
        </Stack>
      </Card>
      <Card title="Commands" headingLevel={3} padding={3} tone="raised">
        <Stack gap={3}>
          <Stack gap={1}>
            <Stack direction="row" gap={2} align="center" wrap>
              <Text weight="medium">Create the project</Text>
              {NOT_YET}
            </Stack>
            <Text size="sm" tone="muted">There is no npm create command for a page yet, so this page does not offer one. Write the files of the layout above, then run the commands below.</Text>
          </Stack>
          <Commands commands={PLUGIN_COMMANDS} copied={copied} onCopy={onCopy} />
        </Stack>
      </Card>
      <Card title="The rules" headingLevel={3} padding={3} tone="raised">
        <RowList label="The rules of a page build" items={PLUGIN_RULES.map((rule) => ({ id: rule.id, primary: rule.text, secondary: rule.detail }))} />
      </Card>
      <Notice tone="warning" icon="alert" title="Check with the plugin checker before installing">
        The guidance for pages says to use no framework. A React bundle contains URL strings, and the checker rejects any it finds unless the host is listed in connect.
        Run the checker on your build first, and list every host the page really needs.
      </Notice>
    </>
  );
}

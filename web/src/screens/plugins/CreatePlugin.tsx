import { Badge, Button, Card, CodeView, CopyCode, Notice, RowList, Stack, Text } from "../../design/primitives";
import { PLUGIN_COMMANDS, PLUGIN_RULES, TEMPLATE_TEXT } from "./createPlugin";

// Create a plugin with Vite, React and TypeScript (UX-07e): what works today (build the dist folder, install it on this
// PC), what does not exist yet (the template, its types, publishing to the community catalog: each says so), the layout
// of the project, the three commands with Copy, the rules as a checklist and the one warning that matters. A section of
// the Plugins page, PC only; nothing here runs a command.

export interface CreatePluginProps {
  /** The text whose Copy was just pressed. */
  copied: string | null;
  onCopy: (text: string) => void;
  onClose: () => void;
}

const NOT_YET = <Badge label="Not available yet" tone="muted" icon="info" />;

export function CreatePlugin({ copied, onCopy, onClose }: CreatePluginProps) {
  return (
    <Card title="Create a plugin" headingLevel={2} actions={<Button size="sm" variant="ghost" icon="close" label="Close" onPress={onClose} />}>
      <Stack gap={4}>
        <Text tone="muted">
          A plugin is one web page you write with Vite, React and TypeScript, built into a dist folder that vth runs in a sandbox. Install it by its id, your name and the plugin's: your-name/my-plugin.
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
                primary: "Start from a template project",
                secondary: "A ready project with the manifest, the build setup and the types of the vth object. Until it exists, write the files below by hand.",
                trailing: NOT_YET,
              },
              {
                id: "publish",
                primary: "Publish to the community catalog",
                secondary: "Share a plugin so anyone can install it from the marketplace.",
                trailing: NOT_YET,
              },
            ]}
          />
        </Card>
        <Card title="The project layout" headingLevel={3} padding={3} tone="raised" actions={NOT_YET}>
          <Stack gap={2}>
            <Text size="sm" tone="muted">
              The files a plugin project holds. The layout is fixed; the template that writes it for you does not exist yet.
            </Text>
            <CodeView label="Project layout of a plugin" code={TEMPLATE_TEXT} plain />
          </Stack>
        </Card>
        <Card title="Commands" headingLevel={3} padding={3} tone="raised">
          <Stack gap={3}>
            <Stack gap={1}>
              <Stack direction="row" gap={2} align="center" wrap>
                <Text weight="medium">Create the project</Text>
                {NOT_YET}
              </Stack>
              <Text size="sm" tone="muted">There is no npm create command for a plugin yet, so this page does not offer one. Write the files of the layout above, then run the commands below.</Text>
            </Stack>
            {PLUGIN_COMMANDS.map((command) => (
              <Stack key={command.id} gap={1}>
                <Text weight="medium">{command.label}</Text>
                <CopyCode label={command.label} value={command.command} wrap copied={copied === command.command} onCopy={() => onCopy(command.command)} />
              </Stack>
            ))}
          </Stack>
        </Card>
        <Card title="The rules" headingLevel={3} padding={3} tone="raised">
          <RowList label="The rules of a plugin build" items={PLUGIN_RULES.map((rule) => ({ id: rule.id, primary: rule.text, secondary: rule.detail }))} />
        </Card>
        <Notice tone="warning" icon="alert" title="Check with the plugin checker before installing">
          The guidance for plugins says to use no framework. A React bundle contains URL strings, and the checker rejects any it finds unless the host is listed in connect.
          Run the checker on your build first, and list every host the plugin really needs.
        </Notice>
      </Stack>
    </Card>
  );
}

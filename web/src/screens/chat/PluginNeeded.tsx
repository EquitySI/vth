import { Button, Code, Notice, Stack, Text } from "../../design/primitives";
import type { MissingHarness } from "./providers";
import { usePluginLook } from "./usePlugin";

// A chat or an agent whose harness nothing on this PC serves (FINAL-7608): which plugin has it, and the Install button that
// opens the review of the Plugins page. The button follows the rules of that page: a page that cannot change plugins has
// none and says why. The names come from the plugin and the catalog and are shown as text.

export type Needing = "This chat" | "This agent" | "These agents";

const needText = (needs: Needing, what: string): string => `${needs} ${needs === "These agents" ? "need" : "needs"} the ${what}`;

export interface PluginNeededProps {
  /** Who needs it. */
  needs: Needing;
  missing: MissingHarness;
  onNavigate: (address: string) => void;
  /** What stays as it is, and what else can be done. */
  note?: string | undefined;
}

export function PluginNeeded({ needs, missing, onNavigate, note }: PluginNeededProps) {
  const { plugin } = missing;
  const look = usePluginLook(plugin !== null);
  if (plugin === null) {
    return (
      <Notice tone="warning" title={needText(needs, `harness ${missing.name}`)}>
        <Text>{missing.hint ?? "Its plugin is not installed on this PC."}</Text>
        {note ? <Text>{note}</Text> : null}
      </Notice>
    );
  }
  const title = look.title(plugin);
  const offer = look.offer(plugin);
  const body = () => {
    switch (offer.state) {
      case "loading":
        return <Text tone="muted">Looking for the plugin…</Text>;
      case "install":
        return (
          <Stack direction="row" gap={2} align="center" wrap>
            <Button label="Install" context={title} icon="download" onPress={() => onNavigate(offer.address)} />
            <Text size="sm" tone="muted">The review opens first. Nothing is installed before you confirm it.</Text>
          </Stack>
        );
      case "command":
        return (
          <>
            <Text>{offer.reason}</Text>
            <Code label="Install command">{offer.line}</Code>
          </>
        );
      case "elsewhere":
        return <Text>{offer.reason}</Text>;
      case "restart":
        return <Text>The plugin is installed. Restart vth to load it.</Text>;
      case "installed":
      case "unlisted":
        return missing.hint ? <Text>{missing.hint}</Text> : null;
    }
  };
  return (
    <Notice tone="warning" title={needText(needs, `plugin ${title}`)}>
      <Stack gap={2}>
        {note ? <Text>{note}</Text> : null}
        {body()}
      </Stack>
    </Notice>
  );
}

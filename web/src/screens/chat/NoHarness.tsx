import { useQuery } from "@tanstack/react-query";
import { Button, Code, Heading, Notice, RowList, Skeleton, Stack, StatusChip, Text } from "../../design/primitives";
import { MARKETPLACE_PATH } from "../plugins/address";
import { readStarters, type StarterRow } from "../plugins/starter";
import { usePluginLook, type PluginOffer } from "./usePlugin";

// Under the empty Chat page of a PC that serves no harness at all (FINAL-7608): the harness plugins vth suggests
// (the starter group `chat`), the ones whose program is on this PC first. Install opens the review of the Plugins page.

/** The starter group of the harnesses. */
const GROUP = "chat";

/** A row of the group as `vth plugins list` gives it: what it is in one line, and whether the program it starts is here. */
type ChatStarter = StarterRow & { line?: string | undefined; program_found?: boolean | undefined };

/** The harness plugins to suggest: the ones whose program was found first, each half in the order of the PC. */
export function suggestedHarnesses(rows: readonly StarterRow[]): ChatStarter[] {
  const group = rows.filter((row) => row.group === GROUP) as ChatStarter[];
  return [...group.filter((row) => row.program_found), ...group.filter((row) => !row.program_found)];
}

type Refused = Extract<PluginOffer, { reason: string }>;

const refusal = (offers: readonly PluginOffer[]) => offers.find((offer): offer is Refused => offer.state === "command" || offer.state === "elsewhere");

export function NoHarness({ onNavigate }: { onNavigate: (address: string) => void }) {
  const starters = useQuery({ queryKey: ["plugins", "starters"], queryFn: readStarters, retry: false, staleTime: 15_000 });
  const look = usePluginLook();
  const rows = suggestedHarnesses(starters.data ?? []);
  const offers = rows.map((row) => look.offer(row.plugin));
  // Why this page has no button is the same for every row: it is said once.
  const why = refusal(offers);
  return (
    <Stack gap={4}>
      <Heading level={2}>Harness plugins to start with</Heading>
      {starters.isPending ? (
        <Skeleton label="Loading the suggested plugins" rows={3} />
      ) : starters.isError ? (
        <Notice tone="danger" title="The suggested plugins did not load" action={{ label: "Try again", onPress: () => void starters.refetch() }}>
          {starters.error instanceof Error ? starters.error.message : "The PC did not answer."}
        </Notice>
      ) : rows.length === 0 ? (
        <Button label="Open the marketplace" variant="secondary" onPress={() => onNavigate(MARKETPLACE_PATH)} />
      ) : (
        <>
          {why ? <Text>{why.reason}</Text> : null}
          <RowList
            label="Suggested harness plugins"
            items={rows.map((row, at) => {
              const offer = offers[at];
              const title = look.title(row.plugin);
              return {
                id: row.plugin,
                primary: <Text weight="medium">{title}</Text>,
                secondary: row.line ? <Text size="sm" tone="muted">{row.line}</Text> : undefined,
                trailing: <StatusChip label={row.program_found ? "Program found on this PC" : "Program not found on this PC"} tone={row.program_found ? "success" : "muted"} icon={row.program_found ? "check" : "info"} />,
                action:
                  offer?.state === "install" ? (
                    <Button label="Install" context={title} size="sm" variant="secondary" onPress={() => onNavigate(offer.address)} />
                  ) : offer?.state === "restart" ? (
                    <Text size="sm">Installed. Restart vth to load it.</Text>
                  ) : undefined,
                actionAt: "end",
                below: offer?.state === "command" ? <Code label="Install command">{offer.line}</Code> : undefined,
              };
            })}
          />
        </>
      )}
    </Stack>
  );
}

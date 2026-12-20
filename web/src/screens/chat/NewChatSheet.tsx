import { useState } from "react";
import type { ChatBotChoice } from "../../design/contract/chat";
import { BottomSheet, GroupList, Icon, Monogram, Notice, Skeleton } from "../../design/primitives";
import type { NewChatForm } from "./chat";
import type { ChatDialogHandlers } from "./ChatDialogs";

// New chat on the phone and tablet: one tap on who to talk to starts the chat. There is no harness or model picker there (Spec 16
// section 18.24): a bot answers with its own, shown as text, and a plain chat takes the first harness that is ready.

/** More bots than this and the sheet gets a search field. */
const SEARCH_FROM = 8;

export function NewChatSheet({
  form,
  bots,
  engines,
  handlers,
}: {
  form: NewChatForm;
  bots: readonly ChatBotChoice[];
  /** What each bot answers with, by id: read only. */
  engines?: Readonly<Record<string, string>> | undefined;
  handlers: Pick<ChatDialogHandlers, "onStart" | "onClose">;
}) {
  const [query, setQuery] = useState("");
  const picked = form.harnesses?.find((harness) => harness.name === form.harness);
  const starting = (bot: string) => form.sending && form.bot === bot;
  const needle = query.trim().toLowerCase();
  const shown = bots.filter((bot) => needle === "" || bot.name.toLowerCase().includes(needle));
  return (
    <BottomSheet
      title="New chat"
      subtitle="Pick who to talk to"
      onClose={handlers.onClose}
      search={bots.length > SEARCH_FROM ? { label: "Find an agent", value: query, onChange: setQuery } : undefined}
      dismissible={!form.sending}
    >
      {form.refusal ? (
        <Notice tone="danger" title="The chat was not started">
          {form.refusal}
        </Notice>
      ) : null}
      {form.harnesses === null ? (
        <Skeleton label="Loading the harnesses" rows={1} />
      ) : (
        <GroupList
          label="Plain chat"
          rows={[
            {
              id: "plain",
              lead: <Icon name="message" size={22} />,
              title: "No agent (plain chat)",
              second: starting("") ? "Starting the chat…" : picked ? `The chat starts with ${picked.display_name}.` : "No harness is ready on the PC. Set one up there first.",
              muted: !picked,
              disabled: !picked || form.sending,
              onPress: picked ? () => handlers.onStart("") : undefined,
            },
          ]}
        />
      )}
      {shown.length > 0 ? (
        <GroupList
          label="Agents"
          rows={shown.map((bot) => ({
            id: bot.id,
            lead: <Monogram name={bot.name} />,
            title: bot.name,
            muted: !bot.enabled,
            disabled: !bot.enabled || form.sending,
            second: !bot.enabled ? "Off: cannot be chatted with" : starting(bot.id) ? "Starting the chat…" : (engines?.[bot.id] ?? "Answers with its own harness and model"),
            onPress: bot.enabled ? () => handlers.onStart(bot.id) : undefined,
          }))}
        />
      ) : null}
    </BottomSheet>
  );
}

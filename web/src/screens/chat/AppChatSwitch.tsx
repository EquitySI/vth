import { useState } from "react";
import type { ChatSession, ChatView as ChatData } from "../../design/contract/chat";
import { Avatar, BottomSheet, Button, GroupList, HarnessIcon, Notice, Section, Text, isDrawnHarness } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { plural } from "../shared/format";
import type { ChatUi } from "./chat";
import { botName, shortAgo } from "./format";
import { sessionPicker } from "./pickers";

// The session switcher below 1024 px (UX-06, design chat): one bottom sheet opened from the chat's header. It lists the
// chats by agent (the words of its search look through the messages), picks one, or starts a new session: the step "New
// session" lists the harnesses, and for an agent with a Home session offers Renew Home, which starts it again and never
// deletes it.

export type SwitchStep = "list" | "new";

export interface AppChatSwitchProps {
  data: ChatData;
  /** The open session, whose agent the new session is for. */
  shown: ChatSession;
  ui: Pick<ChatUi, "query" | "search">;
  /** A reply is being written: no new session meanwhile. */
  running?: boolean | undefined;
  step: SwitchStep;
  onStep: (step: SwitchStep) => void;
  onClose: () => void;
  onSearch: (query: string) => void;
  onOpen: (id: string) => void;
  /** Starts a session with this harness and opens it; the sheet says so until it answers. */
  onNewSession: (harness: string) => Promise<unknown>;
  /** Left out, Renew Home is not offered. */
  onRenew?: (() => void) | undefined;
}

export function AppChatSwitch({ data, shown, ui, running = false, step, onStep, onClose, onSearch, onOpen, onNewSession, onRenew }: AppChatSwitchProps) {
  const now = useNow();
  const agent = botName(data.bots, shown.bot_id);
  const [starting, setStarting] = useState<string | null>(null);
  if (step === "new") {
    const busy = running || starting !== null;
    return (
      <BottomSheet title="New session" subtitle={agent} onClose={onClose} back={() => onStep("list")} dismissible={starting === null}>
        {running ? (
          <Notice tone="info" title="A reply is being written">
            Wait for it, or stop it, before you start a new session.
          </Notice>
        ) : null}
        {onRenew ? (
          <GroupList
            label="Home session"
            rows={[
              {
                id: "renew",
                lead: <Avatar name={agent} size={28} />,
                title: "Renew Home session",
                second: "Starts it fresh. Home is never deleted.",
                disabled: busy,
                onPress: () => {
                  onClose();
                  onRenew();
                },
              },
            ]}
          />
        ) : null}
        <Section label="New session with">
          <GroupList
            label="Harnesses"
            rows={data.harnesses.map((entry) => ({
              id: entry.name,
              lead: isDrawnHarness(entry.name) ? <HarnessIcon harness={entry.name} size={24} decorative /> : undefined,
              title: entry.display_name,
              second: starting === entry.name ? "Starting the session…" : entry.ready ? "Ready" : (entry.reason ?? "Sign in on the PC"),
              muted: !entry.ready,
              disabled: !entry.ready || busy,
              onPress: () => {
                setStarting(entry.name);
                void onNewSession(entry.name).then(onClose);
              },
            }))}
          />
        </Section>
      </BottomSheet>
    );
  }
  const found = sessionPicker(ui, data.sessions, data.bots, now);
  const byId = new Map(data.sessions.map((session) => [session.id, session]));
  const groups = [...new Set(found.options.map((option) => option.group ?? ""))];
  return (
    <BottomSheet
      title="Chats"
      subtitle={agent}
      onClose={onClose}
      search={{ label: "Search chats", value: ui.query, onChange: onSearch }}
      footer={<Button variant="primary" fill icon="plus" label="New session" onPress={() => onStep("new")} />}
    >
      {found.note ? (
        <Text size="sm" tone="muted" announce>
          {found.note}
        </Text>
      ) : null}
      {found.empty ? <Text tone="muted">{found.empty}</Text> : null}
      {groups.map((group) => {
        const options = found.options.filter((option) => (option.group ?? "") === group);
        return (
          <Section key={group} label={group} count={options.length}>
            <GroupList
              label={group}
              rows={options.map((option) => {
                const session = byId.get(option.value);
                return {
                  id: option.value,
                  title: option.label,
                  second: option.detail ?? (session ? plural(session.message_count, "message") : undefined),
                  meta: session?.home && session.title !== "Home" ? "Home" : session?.schedule_id ? "Scheduled" : undefined,
                  time: session ? shortAgo(session.updated_at, now) : option.hint,
                  checked: option.value === shown.id,
                  onPress: () => {
                    if (option.value !== shown.id) {
                      onOpen(option.value);
                    }
                    onClose();
                  },
                };
              })}
            />
          </Section>
        );
      })}
    </BottomSheet>
  );
}

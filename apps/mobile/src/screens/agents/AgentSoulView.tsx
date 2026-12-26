import type { BotSoul } from "../../api/types";
import type { ScreenState } from "../../design/contract/common";
import { GroupCard, Notice, RichText, Skeleton, Stack, Text, TextArea, useT } from "../../design/primitives";
import { SET_ON_COMPUTER } from "../shared/tap";
import { bytesText, limitText, utf8Length } from "./memory";
import { SOUL_LIMIT } from "./soul";

// The soul of an agent, opened from its settings: who it is and how it speaks. It is edited as text and saved with the button
// that comes up when something changed; what was changed on the computer meanwhile is never written over without a choice.
// The soul of the chief of staff and of a department head is read here and set on the computer.

export interface SoulUi {
  /** What was typed; null: nothing was. */
  draft: string | null;
  saving: boolean;
  saved: boolean;
  /** Another version is on the computer than the one that was read. */
  changed: boolean;
  problem: string | null;
}

export const initialSoulUi: SoulUi = { draft: null, saving: false, saved: false, changed: false, problem: null };

/** The text differs from the one that was read: Save and Discard come up. */
export const isEdited = (ui: Pick<SoulUi, "draft">, soul: BotSoul | null): boolean => soul !== null && ui.draft !== null && ui.draft !== soul.text;

export const isTooLong = (ui: Pick<SoulUi, "draft">): boolean => utf8Length(ui.draft ?? "") > SOUL_LIMIT;

export interface AgentSoulViewProps {
  state: ScreenState<BotSoul>;
  ui: SoulUi;
  /** The computer alone sets it. */
  locked: boolean;
  onRetry: () => void;
  onDraft: (text: string) => void;
  /** Drops what was typed and reads the soul again. */
  onReload: () => void;
  onOverwrite: () => void;
}

export function AgentSoulView({ state, ui, locked, onRetry, onDraft, onReload, onOverwrite }: AgentSoulViewProps) {
  const t = useT();
  const { data } = state;
  if (state.status === "loading") {
    return (
      <GroupCard>
        <Skeleton label="Loading the soul" shape="text" rows={8} slow={state.slow} />
      </GroupCard>
    );
  }
  if (data === null) {
    return (
      <Notice tone="danger" title="The soul did not load" action={{ label: "Try again", onPress: onRetry }}>
        {state.error?.message ?? "The computer did not answer."}
      </Notice>
    );
  }
  if (locked) {
    return (
      <Stack gap={4}>
        <GroupCard>
          <RichText text={data.text} />
        </GroupCard>
        <Text tone="muted">{SET_ON_COMPUTER}</Text>
      </Stack>
    );
  }
  const text = ui.draft ?? data.text;
  const bytes = utf8Length(text);
  return (
    <Stack gap={4}>
      {ui.saved ? (
        <Notice tone="success" title="Saved">
          The agent uses it from its next turn.
        </Notice>
      ) : null}
      {ui.problem ? (
        <Notice tone="danger" title="The changes were not saved">
          {ui.problem}
        </Notice>
      ) : null}
      {ui.changed ? (
        <Notice tone="warning" title="Changed on the computer" action={{ label: "Reload", onPress: onReload }} secondaryAction={{ label: "Overwrite", onPress: onOverwrite }}>
          Reload shows what is there now and drops what you typed. Overwrite writes what you typed over it.
        </Notice>
      ) : null}
      <GroupCard>
        <TextArea
          label={t("Who it is and how it speaks")}
          value={text}
          onChange={onDraft}
          rows={14}
          disabled={ui.saving}
          counter={limitText(bytes, SOUL_LIMIT)}
          error={bytes > SOUL_LIMIT ? `It is over its limit by ${bytesText(bytes - SOUL_LIMIT)}.` : undefined}
        />
      </GroupCard>
    </Stack>
  );
}

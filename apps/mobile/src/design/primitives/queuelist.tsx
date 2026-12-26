import { useState } from "react";
import { Pressable, ScrollView, Text as NativeText, TextInput, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Icon, type IconName } from "./icons";
import { InkContext, TABULAR, size as scale, useColors, weight as weights } from "./theme";

// The follow-ups that wait, above the composer: written while the agent was busy, sent in order when the turn ends. Each
// row can be edited in place, removed, or sent now (which stops the turn that runs).

/** Three rows and the edge of the next. */
const TALL = 144;

export interface QueueRow {
  id: string;
  text: string;
}

export interface QueueListProps {
  items: readonly QueueRow[];
  onEdit: (id: string, text: string) => void;
  onRemove: (id: string) => void;
  onSendNow: (id: string) => void;
  /** Stop was pressed: the follow-ups wait for Send now or Resume. */
  paused?: boolean | undefined;
  onResume?: (() => void) | undefined;
  /** One of the rows is being edited from the start. */
  editing?: string | null | undefined;
}

type Face = { icon: IconName; words?: undefined } | { icon?: undefined; words: string };

function Action({ label, icon, words, strong = false, onPress }: Face & { label: string; strong?: boolean; onPress: () => void }) {
  const colors = useColors();
  const ink = strong ? colors.text.link : colors.text.muted;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch, paddingHorizontal: words ? space[2] : 0 }}>
      {icon ? (
        <InkContext.Provider value={ink}>
          <Icon name={icon} size={18} />
        </InkContext.Provider>
      ) : (
        <NativeText style={{ color: ink, fontSize: scale.sm }}>{words}</NativeText>
      )}
    </Pressable>
  );
}

export function QueueList({ items, onEdit, onRemove, onSendNow, paused = false, onResume, editing: first = null }: QueueListProps) {
  const colors = useColors();
  const [editing, setEditing] = useState<string | null>(first);
  const [text, setText] = useState(() => items.find((row) => row.id === first)?.text ?? "");
  // Pressing Edit moves the focus into the field; a row drawn open from the start leaves it where it is.
  const [pressed, setPressed] = useState(false);
  if (items.length === 0) {
    return null;
  }
  const save = (id: string) => {
    if (text.trim() !== "") {
      onEdit(id, text.trim());
    }
    setEditing(null);
  };
  return (
    <View style={{ backgroundColor: colors.bg.surface, borderColor: colors.border.strong, borderRadius: radius.lg, borderStyle: "dashed", borderWidth: borderWidth.thin, minWidth: 0, paddingHorizontal: space[3], paddingVertical: space[2] }}>
      <View style={{ alignItems: "center", columnGap: space[2], flexDirection: "row", flexWrap: "wrap" }}>
        <NativeText accessibilityRole="header" style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>
          {`Queued follow-ups (${items.length})`}
        </NativeText>
        {paused ? (
          <>
            <NativeText accessibilityLiveRegion="polite" style={{ color: colors.text.default, fontSize: scale.sm }}>
              Paused: Send now or Resume
            </NativeText>
            {onResume ? <Action label="Resume" words="Resume" strong onPress={onResume} /> : null}
          </>
        ) : null}
      </View>
      <ScrollView nestedScrollEnabled keyboardShouldPersistTaps="handled" style={{ flexGrow: 0, maxHeight: TALL }}>
        {items.map((row, at) => (
          <View key={row.id} style={{ alignItems: "center", borderTopColor: colors.border.default, borderTopWidth: at === 0 ? 0 : borderWidth.thin, flexDirection: "row", gap: space[1], minHeight: target.touch }}>
            <NativeText accessible={false} style={{ color: colors.text.muted, fontSize: scale.xs, minWidth: 14, ...TABULAR }}>
              {at + 1}
            </NativeText>
            {editing === row.id ? (
              <>
                <TextInput
                  accessibilityLabel={`Edit follow-up ${at + 1}`}
                  autoFocus={pressed}
                  value={text}
                  onChangeText={setText}
                  onSubmitEditing={() => save(row.id)}
                  returnKeyType="done"
                  style={{ backgroundColor: colors.bg.canvas, borderColor: colors.border.strong, borderRadius: radius.md, borderWidth: borderWidth.thin, color: colors.text.default, flex: 1, fontSize: scale.md, minHeight: target.touch, minWidth: 0, paddingHorizontal: space[3], paddingVertical: 0 }}
                />
                <Action label={`Save follow-up ${at + 1}`} words="Save" strong onPress={() => save(row.id)} />
                <Action label={`Cancel the edit of follow-up ${at + 1}`} words="Cancel" onPress={() => setEditing(null)} />
              </>
            ) : (
              <>
                <NativeText translate="no" numberOfLines={1} style={{ color: colors.text.default, flex: 1, fontSize: scale.md, minWidth: 0 }}>
                  {row.text}
                </NativeText>
                <Action
                  label={`Edit follow-up ${at + 1}`}
                  icon="edit"
                  onPress={() => {
                    setText(row.text);
                    setPressed(true);
                    setEditing(row.id);
                  }}
                />
                <Action label={`Remove follow-up ${at + 1}`} icon="trash" onPress={() => onRemove(row.id)} />
                <Action label={`Send now: follow-up ${at + 1}`} words="Send now" strong onPress={() => onSendNow(row.id)} />
              </>
            )}
          </View>
        ))}
      </ScrollView>
    </View>
  );
}

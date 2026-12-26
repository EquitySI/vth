import { Pressable, Text as NativeText } from "react-native";
import { useT } from "../i18n";
import { radius, space, target } from "../tokens/tokens";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors } from "./theme";

export interface SessionSwitchProps {
  /** The title of the open chat. */
  title: string;
  /** What the button is for, read before the title: "Switch chat". */
  label: string;
  onPress: () => void;
}

/** Under the agent's name in the header of a chat: the chat's title, which opens the sheet with the other chats. */
export function SessionSwitch({ title, label, onPress }: SessionSwitchProps) {
  const colors = useColors();
  const t = useT();
  return (
    <Pressable
      translate="no"
      accessibilityRole="button"
      accessibilityLabel={`${t(label)}: ${title}`}
      onPress={onPress}
      style={({ pressed }) => ({
        alignItems: "center",
        alignSelf: "flex-start",
        backgroundColor: pressed ? colors.bg.hover : "transparent",
        borderRadius: radius.md,
        flexDirection: "row",
        gap: space[1],
        marginLeft: -space[2],
        maxWidth: "100%",
        minHeight: target.touch,
        minWidth: target.touch,
        paddingHorizontal: space[2],
      })}
    >
      <NativeText translate="no" numberOfLines={1} style={{ color: colors.text.muted, flexShrink: 1, fontSize: scale.sm }}>
        {title}
      </NativeText>
      <InkContext.Provider value={colors.text.muted}>
        <Icon name="chevronDown" size={16} />
      </InkContext.Provider>
    </Pressable>
  );
}

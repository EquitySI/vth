import type { ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import type { AvatarArt } from "../contract/agents";
import { own, useT } from "../i18n";
import { app, borderWidth, radius, space, target } from "../tokens/tokens";
import { Avatar } from "./avatar";
import { HarnessBadge } from "./harnessbadge";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

// The two cards of an agent: who it is, at the top of its page, and a role that can be hired.

/** The card at the top of an agent's page: its picture, its state with the way to change it, and what it does. */
export function IdentityCard({ picture, state, text, action }: { picture: ReactNode; state: ReactNode; text: string; action?: ReactNode | undefined }) {
  const colors = useColors();
  return (
    <View style={{ backgroundColor: colors.app.card, borderRadius: app.cardRadius, flexDirection: "row", gap: space[4], minWidth: 0, padding: space[5] }}>
      {picture}
      <View style={{ flex: 1, gap: space[1], minWidth: 0 }}>
        <View style={{ alignItems: "center", flexDirection: "row", justifyContent: "space-between", minHeight: action ? target.touch : undefined }}>
          <View style={{ flexShrink: 1 }}>{state}</View>
          {action}
        </View>
        {text ? (
          <NativeText translate="no" style={{ color: colors.text.muted, fontSize: scale.md }}>
            {text}
          </NativeText>
        ) : null}
      </View>
    </View>
  );
}

export interface RoleCardProps {
  name: string;
  /** One line: what it does. */
  job: string;
  department: string;
  /** It leads its department. */
  head: boolean;
  art: AvatarArt;
  harness: string;
  model: string | null;
  skills: readonly string[];
  /** Why it cannot be hired yet; null: it can. */
  closed: string | null;
  /** Cards are being picked: this one is, or is not. */
  picked?: boolean | undefined;
  onPick?: (() => void) | undefined;
}

const MOST_SKILLS = 3;

/** A role of the team: what it does, what it answers with and what it knows. While roles are picked the whole card ticks. */
export function RoleCard({ name, job, department, head, art, harness, model, skills, closed, picked, onPick }: RoleCardProps) {
  const t = useT();
  const colors = useColors();
  const pick = closed === null && picked !== undefined;
  const more = skills.length - MOST_SKILLS;
  const place = head ? `${own(department)} · ${t("Head")}` : own(department);
  const chip = (text: string) => (
    <View key={text} style={{ backgroundColor: colors.bg.highlight, borderRadius: radius.sm, paddingHorizontal: space[2], paddingVertical: 1 }}>
      <NativeText translate="no" style={{ color: colors.text.default, fontSize: scale.xs }}>
        {text}
      </NativeText>
    </View>
  );
  const body = (
    <>
      <View style={{ alignItems: "center", flexDirection: "row", gap: space[3] }}>
        <Avatar name={name} art={art} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <NativeText style={{ color: colors.text.default, fontSize: app.rowTitle, fontWeight: weights.bold }}>{own(name)}</NativeText>
          <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{place}</NativeText>
        </View>
        {pick ? (
          <View
            style={{
              alignItems: "center",
              backgroundColor: picked ? colors.action.primary : "transparent",
              borderColor: picked ? colors.action.primary : colors.border.strong,
              borderRadius: radius.sm,
              borderWidth: borderWidth.thin,
              height: 22,
              justifyContent: "center",
              width: 22,
            }}
          >
            <InkContext.Provider value={colors.text.onAction}>{picked ? <Icon name="check" size={16} /> : null}</InkContext.Provider>
          </View>
        ) : null}
      </View>
      <NativeText style={{ color: colors.text.muted, fontSize: scale.md }}>{own(job)}</NativeText>
      {closed === null ? (
        <>
          <View style={{ alignItems: "center", flexDirection: "row", gap: space[2] }}>
            <HarnessBadge harness={harness} />
            <NativeText translate="no" style={{ color: colors.text.default, flexShrink: 1, fontSize: scale.sm }}>
              {model === null ? harness : `${harness} · ${model}`}
            </NativeText>
          </View>
          {skills.length > 0 ? (
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[1] }}>
              {skills.slice(0, MOST_SKILLS).map(chip)}
              {more > 0 ? chip(`+${more}`) : null}
            </View>
          ) : null}
        </>
      ) : (
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[2] }}>
          <Icon name="lock" size={16} />
          <NativeText style={{ color: colors.text.muted, flexShrink: 1, fontSize: scale.sm }}>{closed}</NativeText>
        </View>
      )}
    </>
  );
  const look = {
    backgroundColor: colors.app.card,
    borderColor: picked ? colors.action.primary : "transparent",
    borderRadius: app.cardRadius,
    borderWidth: borderWidth.thin,
    gap: space[2],
    padding: space[5],
  } as const;
  return pick ? (
    <Pressable accessibilityRole="checkbox" accessibilityLabel={[own(name), place, own(job)].join(", ")} accessibilityState={{ checked: picked }} onPress={onPick} style={look}>
      {body}
    </Pressable>
  ) : (
    <View style={look}>{body}</View>
  );
}

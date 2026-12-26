import { Text as NativeText, View } from "react-native";
import { borderWidth, radius, space } from "../tokens/tokens";
import { Icon, type IconName } from "./icons";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

/** What stands for a picture or a chart of a reply: the phone draws neither, and loads nothing for them. */
export const OPEN_ON_PC = "Open it on the PC";

export interface OnThePcProps {
  icon: IconName;
  /** What it shows, in the words of the reply. */
  about: string;
}

/** A framed note: what is there, and where to see it. */
export function OnThePc({ icon, about }: OnThePcProps) {
  const colors = useColors();
  return (
    <View style={{ alignItems: "center", backgroundColor: colors.bg.raised, borderColor: colors.border.strong, borderRadius: radius.md, borderStyle: "dashed", borderWidth: borderWidth.thin, gap: space[1], padding: space[5] }}>
      <InkContext.Provider value={colors.text.muted}>
        <Icon name={icon} size={20} />
      </InkContext.Provider>
      <NativeText style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.medium, textAlign: "center" }}>{OPEN_ON_PC}</NativeText>
      {about === "" ? null : (
        <NativeText translate="no" style={{ color: colors.text.muted, fontSize: scale.sm, textAlign: "center" }}>
          {about}
        </NativeText>
      )}
    </View>
  );
}

export interface FigureProps {
  /** What the picture shows, in words. */
  alt: string;
  caption: string | null;
}

/** A picture in a reply. It is a file of the PC, so the phone says what it shows and where it is. */
export function Figure({ alt, caption }: FigureProps) {
  const colors = useColors();
  return (
    <View accessibilityLabel={`Picture: ${alt}`} style={{ gap: space[1], minWidth: 0 }}>
      <OnThePc icon="file" about={alt} />
      {caption && caption !== alt ? (
        <NativeText translate="no" style={{ color: colors.text.muted, fontSize: scale.sm }}>
          {caption}
        </NativeText>
      ) : null}
    </View>
  );
}

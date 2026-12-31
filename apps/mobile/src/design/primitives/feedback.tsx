import type { ReactNode } from "react";
import { ScrollView, Text as NativeText, View } from "react-native";
import { app, borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { Button, FootContext, type ButtonProps } from "./controls";
import { useViewportWidth, widthClassOf } from "./device";
import { Icon, type IconName } from "./icons";
import { KeyboardRoom } from "./keyboard";
import { useEdges } from "./safetop";
import { Heading, Text, type Tone } from "./text";
import { InkContext, SCRIM, shadow, size as scale, useColors, weight as weights } from "./theme";
import { useTitleFit } from "./titlefit";
import { AsText } from "./words";
import { AppWindow, ChangesWait, WindowPanel } from "./window";

export interface BadgeProps {
  label: string;
  tone?: Tone | undefined;
  /** A dot before the label: a state that holds (live, halted); the label still says it. */
  dot?: boolean | undefined;
  icon?: IconName | undefined;
  /** Read the label out when it changes (a live status), politely. */
  announce?: boolean | undefined;
  /** An outline instead of a tint: the less important of two badges. */
  quiet?: boolean | undefined;
}

/** A short status. Its meaning is in the label, never in the color alone. */
export function Badge({ label, tone = "default", dot = false, icon, announce = false, quiet = false }: BadgeProps) {
  const colors = useColors();
  const tint = {
    success: [colors.status.successBg, colors.status.success],
    warning: [colors.status.warningBg, colors.status.warning],
    danger: [colors.status.dangerBg, colors.status.danger],
    info: [colors.status.infoBg, colors.status.info],
  } as const;
  const tinted = tint[tone as keyof typeof tint];
  const ink = tinted ? tinted[1] : tone === "muted" || tone === "faint" ? (tone === "muted" ? colors.text.muted : colors.text.faint) : colors.text.default;
  return (
    <View
      accessibilityLiveRegion={announce ? "polite" : undefined}
      style={{
        alignItems: "center",
        alignSelf: "flex-start",
        backgroundColor: quiet ? "transparent" : tinted ? tinted[0] : colors.bg.raised,
        borderColor: quiet ? ink : tinted ? "transparent" : colors.border.default,
        borderRadius: radius.pill,
        borderWidth: borderWidth.thin,
        flexDirection: "row",
        gap: space[1],
        paddingHorizontal: space[2],
        paddingVertical: 1,
      }}
    >
      <InkContext.Provider value={ink}>
        {dot ? <View accessible={false} style={{ backgroundColor: ink, borderRadius: radius.pill, height: 6, width: 6 }} /> : null}
        {icon ? <Icon name={icon} size={14} /> : null}
        <NativeText numberOfLines={1} style={{ color: ink, fontSize: scale.xs, fontWeight: weights.medium }}>
          {label}
        </NativeText>
      </InkContext.Provider>
    </View>
  );
}

type Action = Pick<ButtonProps, "label" | "onPress"> & { variant?: ButtonProps["variant"] };

export interface NoticeProps {
  title: string;
  tone?: "info" | "success" | "warning" | "danger" | undefined;
  children?: ReactNode | undefined;
  action?: Action | undefined;
  secondaryAction?: Action | undefined;
  /** A bar across the top of a screen or the app (a connection banner), not a card in the flow. */
  banner?: boolean | undefined;
  /** Replace the default icon. */
  icon?: IconName | undefined;
}

const noticeIcon: Record<NonNullable<NoticeProps["tone"]>, IconName> = {
  info: "info",
  success: "check",
  warning: "alert",
  danger: "alert",
};

/** A message about the screen's state. A danger notice is an alert; the others are read politely. */
export function Notice({ title, tone = "info", children, action, secondaryAction, banner = false, icon }: NoticeProps) {
  const colors = useColors();
  const look = {
    info: [colors.status.infoBg, colors.status.infoFill, colors.status.info],
    success: [colors.status.successBg, colors.status.successFill, colors.status.success],
    warning: [colors.status.warningBg, colors.status.warningFill, colors.status.warning],
    danger: [colors.status.dangerBg, colors.status.dangerFill, colors.status.danger],
  }[tone];
  return (
    <View
      accessibilityRole={tone === "danger" ? "alert" : undefined}
      accessibilityLiveRegion={tone === "danger" ? "assertive" : "polite"}
      style={{
        alignItems: "flex-start",
        backgroundColor: look[0],
        borderColor: look[1],
        borderRadius: banner ? 0 : app.cardRadius,
        borderWidth: banner ? 0 : borderWidth.thin,
        flexDirection: "row",
        gap: space[2],
        paddingHorizontal: banner ? space[4] : space[5],
        paddingVertical: banner ? space[2] : space[4],
      }}
    >
      <View style={{ paddingTop: 1 }}>
        <InkContext.Provider value={look[2]}>
          <Icon name={icon ?? noticeIcon[tone]} size={16} />
        </InkContext.Provider>
      </View>
      <View style={{ flex: 1, gap: 2, minWidth: 0 }}>
        <NativeText style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.bold }}>{title}</NativeText>
        {children ? <Text>{children}</Text> : null}
        {action || secondaryAction ? (
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2], marginTop: space[1] }}>
            {action ? <Button size="sm" variant={action.variant ?? "secondary"} label={action.label} onPress={action.onPress} /> : null}
            {secondaryAction ? (
              <Button size="sm" variant={secondaryAction.variant ?? "ghost"} label={secondaryAction.label} onPress={secondaryAction.onPress} />
            ) : null}
          </View>
        ) : null}
      </View>
    </View>
  );
}

export interface EmptyStateProps {
  title: string;
  children?: ReactNode | undefined;
  icon?: IconName | undefined;
  action?: Action | undefined;
  secondaryAction?: Action | undefined;
  headingLevel?: 2 | 3 | undefined;
}

/** Nothing to show yet: what will appear here and how it gets here. Never a blank page. Its texts are as wide as there is room
 * and stand in the middle by their alignment: a box as wide as its words can lose the last one to a line that is not drawn. */
export function EmptyState({ title, children, icon = "info", action, secondaryAction, headingLevel = 2 }: EmptyStateProps) {
  const colors = useColors();
  return (
    <View style={{ alignSelf: "center", gap: space[1], maxWidth: 460, padding: space[4], width: "100%" }}>
      <View style={{ alignItems: "center", alignSelf: "center", backgroundColor: colors.bg.highlight, borderRadius: radius.pill, height: space[7], justifyContent: "center", marginBottom: space[1], width: space[7] }}>
        <InkContext.Provider value={colors.status.info}>
          <Icon name={icon} size={18} />
        </InkContext.Provider>
      </View>
      <Heading level={headingLevel} align="center">
        {title}
      </Heading>
      {children ? (
        <View style={{ gap: space[1] }}>
          <AsText align="center">{children}</AsText>
        </View>
      ) : null}
      {action || secondaryAction ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2], justifyContent: "center", marginTop: space[2] }}>
          {action ? <Button variant={action.variant ?? "primary"} label={action.label} onPress={action.onPress} /> : null}
          {secondaryAction ? (
            <Button variant={secondaryAction.variant ?? "ghost"} label={secondaryAction.label} onPress={secondaryAction.onPress} />
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

export interface DialogProps {
  title: string;
  children: ReactNode;
  /** The buttons, last one the main action. */
  actions: ReactNode;
  onClose: () => void;
  tone?: "default" | "danger" | undefined;
  /** Wide screens show a dialog in the middle; a phone shows it as a sheet from the bottom. */
  icon?: IconName | undefined;
  /** A dialog that holds a whole screen's worth, such as an alpha with its chart and source. */
  size?: "default" | "wide" | undefined;
  /** False while an action it asked for is on its way: Close is disabled and the back button does nothing. */
  dismissible?: boolean | undefined;
  /** What stays above the buttons, outside what scrolls: why a button is off, a field that unlocks it. */
  note?: ReactNode | undefined;
}

/** A modal question: a sheet from the bottom on a phone, a card in the middle on a tablet. It closes on its Close
 * button and on the back button. It is a window of its own, so it keeps clear of the device's edges itself, and what it
 * holds stays above an open keyboard. */
export function Dialog({ title, children, actions, onClose, tone = "default", icon, size = "default", dismissible = true, note }: DialogProps) {
  const colors = useColors();
  const edges = useEdges();
  // By the window and not by the pane that asks: a question is over all of it.
  const width = useViewportWidth();
  const sheet = widthClassOf(width) === "phone";
  const around = sheet ? 0 : space[4];
  const widest = size === "wide" ? layout.dialog * 1.8 : layout.dialog;
  const room = Math.min(width - 2 * around - edges.left - edges.right, widest) - 2 * space[5];
  // Close, and the mark before the title, stand beside it.
  const fit = useTitleFit(title, app.sheetTitle, room - target.touch - space[3] - (icon ? target.control + space[3] : 0));
  return (
    <AppWindow testID="dialog" motion={sheet ? "slide" : "fade"} onRequestClose={dismissible ? onClose : undefined} turns>
      <KeyboardRoom style={{ backgroundColor: SCRIM, flex: 1 }}>
        <View
          style={{
            flex: 1,
            justifyContent: sheet ? "flex-end" : "center",
            paddingBottom: sheet ? 0 : around + edges.bottom,
            paddingLeft: around + edges.left,
            paddingRight: around + edges.right,
            paddingTop: around + edges.top,
          }}
        >
          <WindowPanel
            accessibilityViewIsModal
            accessibilityLabel={title}
            style={{
              alignSelf: "center",
              backgroundColor: colors.bg.surface,
              borderRadius: sheet ? undefined : app.sheetRadius,
              borderTopLeftRadius: app.sheetRadius,
              borderTopRightRadius: app.sheetRadius,
              gap: space[3],
              maxHeight: "100%",
              maxWidth: widest,
              paddingBottom: space[5] + (sheet ? edges.bottom : 0),
              paddingHorizontal: space[5],
              paddingTop: space[4],
              width: "100%",
              ...shadow.dialog,
            }}
          >
            {sheet ? <View accessible={false} style={{ alignSelf: "center", backgroundColor: colors.text.faint, borderRadius: radius.pill, height: app.grabHeight, opacity: 0.5, width: app.grabWidth }} /> : null}
            <View style={{ alignItems: "center", flexDirection: "row", gap: space[3] }}>
              {icon ? (
                <View style={{ alignItems: "center", backgroundColor: tone === "danger" ? colors.status.dangerBg : colors.status.infoBg, borderRadius: radius.pill, height: target.control, justifyContent: "center", width: target.control }}>
                  <InkContext.Provider value={tone === "danger" ? colors.status.danger : colors.status.info}>
                    <Icon name={icon} size={16} />
                  </InkContext.Provider>
                </View>
              ) : null}
              <NativeText accessibilityRole="header" maxFontSizeMultiplier={fit.maxFontSizeMultiplier} style={{ color: colors.text.default, flex: 1, fontSize: fit.fontSize, fontWeight: weights.bold, textAlign: "center" }}>
                {title}
              </NativeText>
              <Button label="Close" iconOnly icon="close" variant="ghost" disabled={!dismissible} onPress={onClose} />
            </View>
            <ScrollView accessibilityLabel={size === "wide" ? `Details of ${title}` : undefined} style={{ flexShrink: 1 }} contentContainerStyle={{ gap: space[3] }} keyboardShouldPersistTaps="handled">
              <AsText>{children}</AsText>
            </ScrollView>
            {note ? (
              <View style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, paddingTop: space[3] }}>
                <AsText tone="muted">{note}</AsText>
              </View>
            ) : null}
            <View style={{ flexDirection: sheet ? "column-reverse" : "row", flexWrap: sheet ? "nowrap" : "wrap", gap: space[2], justifyContent: "flex-end" }}>
              <FootContext.Provider value={sheet}>
                <ChangesWait>{actions}</ChangesWait>
              </FootContext.Provider>
            </View>
          </WindowPanel>
        </View>
      </KeyboardRoom>
    </AppWindow>
  );
}

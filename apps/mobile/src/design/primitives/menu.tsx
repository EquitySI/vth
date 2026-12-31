import { useState, type ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, TextInput, View } from "react-native";
import { app, borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { useT } from "../i18n";
import { useViewportWidth } from "./device";
import { Icon, type IconName } from "./icons";
import { InkContext, SCRIM, shadow, size as scale, useColors, weight as weights } from "./theme";
import { useTitleFit } from "./titlefit";
import { AppWindow, WindowPanel } from "./window";

// Every dropdown of the app has one look and one behaviour, from this file: Select (pick a value), Menu (pick an
// action) and the popup under both. On the app the popup is a sheet from the bottom edge: it closes on its Close
// button, on a press outside it and on the back button.

export interface Option {
  value: string;
  label: string;
  /** A second line under the label; disabled options keep their label and say why here. */
  detail?: string | undefined;
  disabled?: boolean | undefined;
  /** Options with the same group sit together under it as a heading. */
  group?: string | undefined;
  /** At the end of the row: how long ago, a short state. */
  hint?: string | undefined;
}

/** A search the caller runs (over more than the labels, or on the server): the Select shows what it is given. */
export interface SelectSearch {
  /** What the box holds; the caller keeps it, and gets "" when the list closes. */
  query: string;
  onQuery: (query: string) => void;
  /** A line under the box: how to search, or how much was found. */
  note?: string | undefined;
  /** What the list says when it has no option: searching, nothing found, the search failed. */
  empty?: string | undefined;
}

/** The popup under every dropdown of the app: a sheet from the bottom edge in a native modal. */
export function PopupSheet({ title, onClose, header, children }: { title: string; onClose: () => void; header?: ReactNode | undefined; children: ReactNode }) {
  const colors = useColors();
  // Close stands beside it.
  const fit = useTitleFit(title, app.sheetTitle, Math.min(useViewportWidth(), layout.sheet) - 2 * space[4] - target.touch);
  return (
    <AppWindow testID="popup-sheet" motion="slide" onRequestClose={onClose}>
      <View style={{ backgroundColor: SCRIM, flex: 1, justifyContent: "flex-end", paddingTop: space[6] }}>
        <Pressable accessible={false} focusable={false} testID="sheet-outside" onPress={onClose} style={{ flex: 1 }} />
        <WindowPanel
          accessibilityViewIsModal
          accessibilityLabel={title}
          style={{
            alignSelf: "center",
            backgroundColor: colors.bg.raised,
            borderTopLeftRadius: app.sheetRadius,
            borderTopRightRadius: app.sheetRadius,
            gap: space[2],
            maxHeight: "100%",
            maxWidth: layout.sheet,
            paddingBottom: space[5],
            paddingHorizontal: space[4],
            paddingTop: space[3],
            width: "100%",
            ...shadow.sheet,
          }}
        >
          <View accessible={false} style={{ alignSelf: "center", backgroundColor: colors.text.faint, borderRadius: radius.pill, height: app.grabHeight, opacity: 0.5, width: app.grabWidth }} />
          <View style={{ alignItems: "center", flexDirection: "row", justifyContent: "space-between" }}>
            <NativeText accessibilityRole="header" maxFontSizeMultiplier={fit.maxFontSizeMultiplier} style={{ color: colors.text.default, flexShrink: 1, fontSize: fit.fontSize, fontWeight: weights.bold }}>
              {title}
            </NativeText>
            <Pressable accessibilityRole="button" accessibilityLabel="Close" onPress={onClose} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
              <InkContext.Provider value={colors.text.muted}>
                <Icon name="close" size={16} />
              </InkContext.Provider>
            </Pressable>
          </View>
          {header}
          <ScrollView style={{ flexShrink: 1 }} keyboardShouldPersistTaps="handled">
            {children}
          </ScrollView>
        </WindowPanel>
      </View>
    </AppWindow>
  );
}

/** One row of a popup: the text, a second line, a hint and a check. */
function Row({
  label,
  detail,
  hint,
  icon,
  checked,
  selected,
  disabled,
  danger,
  role,
  onPress,
}: {
  label: string;
  detail?: string | undefined;
  hint?: string | undefined;
  icon?: IconName | undefined;
  checked?: boolean | undefined;
  selected?: boolean | undefined;
  disabled?: boolean | undefined;
  danger?: boolean | undefined;
  role: "menuitem" | "option";
  onPress: () => void;
}) {
  const colors = useColors();
  const ink = disabled ? colors.text.faint : danger ? colors.status.danger : colors.text.default;
  return (
    <Pressable
      role={role}
      accessibilityLabel={label}
      accessibilityState={{ disabled: Boolean(disabled), selected: selected ?? false, ...(checked === undefined ? {} : { checked }) }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => ({
        alignItems: "center",
        backgroundColor: pressed ? colors.bg.hover : "transparent",
        borderRadius: radius.md,
        flexDirection: "row",
        gap: space[3],
        minHeight: target.touch,
        paddingHorizontal: space[3],
        paddingVertical: space[2],
      })}
    >
      {icon ? (
        <InkContext.Provider value={ink}>
          <Icon name={icon} size={16} />
        </InkContext.Provider>
      ) : null}
      <View style={{ flex: 1, minWidth: 0 }}>
        <NativeText style={{ color: ink, fontSize: scale.md }}>{label}</NativeText>
        {detail ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{detail}</NativeText> : null}
      </View>
      {hint ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{hint}</NativeText> : null}
      {checked || selected ? (
        <InkContext.Provider value={colors.action.primary}>
          <Icon name="check" size={16} />
        </InkContext.Provider>
      ) : null}
    </Pressable>
  );
}

function GroupHeading({ children }: { children: string }) {
  const colors = useColors();
  return (
    <NativeText accessibilityRole="header" style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium, paddingHorizontal: space[3], paddingTop: space[2] }}>
      {children}
    </NativeText>
  );
}

export interface SelectProps {
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
  hint?: string | undefined;
  error?: string | undefined;
  disabled?: boolean | undefined;
  /** In a toolbar: one line, with the label inside the control. */
  inline?: boolean | undefined;
  /** A search box at the top of the list, for long lists (chat sessions, symbols). */
  searchable?: boolean | undefined;
  /** What the control shows when the value is none of the options. */
  placeholder?: string | undefined;
  /** Open at first: the gallery draws the open list with it. */
  defaultOpen?: boolean | undefined;
  /** The caller searches: a search box, `options` is what was found and the list is not filtered here. */
  search?: SelectSearch | undefined;
  /** No visible label: the control shows its value alone (a header, a composer). The label stays its name. */
  bare?: boolean | undefined;
  /** ghost: no border until it is pointed at, as a Menu's. */
  look?: "button" | "ghost" | undefined;
}

export function Select(props: SelectProps) {
  const t = useT();
  const colors = useColors();
  const { label, value, options, onChange, hint, error, disabled, inline, placeholder, defaultOpen, search: outside, bare, look = "button" } = props;
  const searchable = props.searchable || outside !== undefined;
  const [open, setOpen] = useState(Boolean(defaultOpen));
  const [typed, setTyped] = useState("");
  const query = outside ? outside.query : typed;
  const selected = options.find((option) => option.value === value);
  const words = outside ? "" : query.trim().toLowerCase();
  // The words typed may be the ones shown, in the chosen language, or the English ones.
  const shown = words ? options.filter((option) => `${option.label} ${t(option.label)} ${option.detail ?? ""}`.toLowerCase().includes(words)) : options;
  const close = () => {
    setOpen(false);
    setTyped("");
    outside?.onQuery("");
  };
  const pick = (option: Option) => {
    if (option.disabled) {
      return;
    }
    close();
    if (option.value !== value) {
      onChange(option.value);
    }
  };
  const ghost = look === "ghost";
  return (
    <View style={{ flexShrink: 1, gap: space[1], minWidth: 0 }}>
      {inline || bare ? null : <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>{label}</NativeText>}
      <Pressable
        role="combobox"
        accessibilityLabel={label}
        accessibilityValue={{ text: selected?.label ?? placeholder ?? "" }}
        accessibilityState={{ disabled: Boolean(disabled), expanded: open }}
        accessibilityHint={error ?? hint}
        disabled={disabled}
        onPress={() => setOpen(true)}
        style={{
          alignItems: "center",
          backgroundColor: ghost ? "transparent" : colors.bg.surface,
          borderColor: error ? colors.status.danger : ghost ? "transparent" : colors.border.strong,
          borderRadius: radius.md,
          borderWidth: borderWidth.thin,
          flexDirection: "row",
          gap: space[2],
          minHeight: target.touch,
          opacity: disabled ? 0.5 : 1,
          paddingHorizontal: space[3],
        }}
      >
        {inline ? <NativeText style={{ color: colors.text.muted, fontSize: scale.md }}>{label}</NativeText> : null}
        <NativeText numberOfLines={1} style={{ color: selected ? colors.text.default : colors.text.muted, flex: 1, fontSize: scale.md }}>
          {selected?.label ?? placeholder ?? ""}
        </NativeText>
        <InkContext.Provider value={colors.text.muted}>
          <Icon name="chevronDown" size={14} />
        </InkContext.Provider>
      </Pressable>
      {error ? (
        <View accessibilityLiveRegion="polite" style={{ alignItems: "flex-start", flexDirection: "row", gap: space[1] }}>
          <InkContext.Provider value={colors.status.danger}>
            <Icon name="alert" size={14} />
          </InkContext.Provider>
          <NativeText style={{ color: colors.status.danger, flexShrink: 1, fontSize: scale.sm }}>{error}</NativeText>
        </View>
      ) : null}
      {hint ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{hint}</NativeText> : null}
      {open ? (
        <PopupSheet
          title={label}
          onClose={close}
          header={
            <>
              {searchable ? (
                <View style={{ alignItems: "center", backgroundColor: colors.bg.surface, borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[3] }}>
                  <InkContext.Provider value={colors.text.muted}>
                    <Icon name="search" size={14} />
                  </InkContext.Provider>
                  <TextInput
                    accessibilityLabel={`Search ${label}`}
                    placeholder="Search"
                    placeholderTextColor={colors.text.muted}
                    value={query}
                    onChangeText={(text) => (outside?.onQuery ?? setTyped)(text)}
                    autoCapitalize="none"
                    autoCorrect={false}
                    style={{ color: colors.text.default, flex: 1, fontSize: scale.md, minHeight: target.touch }}
                  />
                </View>
              ) : null}
              {outside?.note ? (
                <NativeText accessibilityLiveRegion="polite" style={{ color: colors.text.muted, fontSize: scale.sm }}>
                  {outside.note}
                </NativeText>
              ) : null}
            </>
          }
        >
          <View accessibilityRole="list" accessibilityLabel={label}>
            {shown.length === 0 ? (
              <NativeText style={{ color: colors.text.muted, fontSize: scale.md, padding: space[3] }}>{outside?.empty ?? "No match"}</NativeText>
            ) : null}
            {shown.map((option, index) => (
              <View key={option.value}>
                {option.group && option.group !== shown[index - 1]?.group ? <GroupHeading>{option.group}</GroupHeading> : null}
                <Row role="option" label={option.label} detail={option.detail} hint={option.hint} selected={option.value === value} disabled={option.disabled} onPress={() => pick(option)} />
              </View>
            ))}
          </View>
        </PopupSheet>
      ) : null}
    </View>
  );
}

export interface MenuItem {
  id: string;
  label: string;
  icon?: IconName | undefined;
  detail?: string | undefined;
  /** At the end of the row: a shortcut or the current value. */
  hint?: string | undefined;
  /** A choice that is on or off; leave out for a plain action. */
  checked?: boolean | undefined;
  disabled?: boolean | undefined;
  danger?: boolean | undefined;
}

export interface MenuGroup {
  id: string;
  label?: string | undefined;
  items: MenuItem[];
}

export interface MenuProps {
  /** The trigger's accessible name, and what it shows unless `text` says otherwise. */
  label: string;
  groups: MenuGroup[];
  onPick: (id: string) => void;
  text?: string | undefined;
  icon?: IconName | undefined;
  iconOnly?: boolean | undefined;
  /** button: bordered; ghost: no border; row: a full-width row of the sidebar; danger: stops something;
   * tab: an icon over its label, in the app's navigation. */
  look?: "button" | "ghost" | "row" | "danger" | "tab" | undefined;
  /** A muted line at the top of the popup: where you are signed in, which PC. */
  header?: string | undefined;
  side?: "top" | "bottom" | undefined;
  align?: "start" | "end" | undefined;
  /** A short count on the trigger. */
  badge?: string | undefined;
  disabled?: boolean | undefined;
  defaultOpen?: boolean | undefined;
}

export function Menu(props: MenuProps) {
  const t = useT();
  const colors = useColors();
  const { label, groups, onPick, text, icon, iconOnly, look = "button", header, badge, disabled } = props;
  const [open, setOpen] = useState(Boolean(props.defaultOpen));
  const close = () => setOpen(false);
  const pick = (item: MenuItem) => {
    if (item.disabled) {
      return;
    }
    close();
    onPick(item.id);
  };
  const tab = look === "tab";
  const framed = look === "button" || look === "danger";
  const ink = look === "danger" ? colors.status.danger : tab ? colors.text.muted : colors.text.default;
  return (
    <>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={badge ? `${t(label)}, ${t(badge)}` : label}
        accessibilityState={{ disabled: Boolean(disabled), expanded: open }}
        disabled={disabled}
        onPress={() => setOpen((was) => !was)}
        style={({ pressed }) => ({
          alignItems: "center",
          alignSelf: look === "row" ? "stretch" : "flex-start",
          backgroundColor: pressed ? colors.bg.hover : "transparent",
          borderColor: framed ? (look === "danger" ? colors.status.danger : colors.border.strong) : "transparent",
          borderRadius: radius.md,
          borderWidth: borderWidth.thin,
          flexDirection: tab ? "column" : "row",
          gap: tab ? 2 : space[2],
          justifyContent: tab ? "center" : "flex-start",
          minHeight: target.touch,
          minWidth: target.touch,
          opacity: disabled ? 0.5 : 1,
          paddingHorizontal: space[3],
        })}
      >
        <InkContext.Provider value={ink}>
          {icon ? <Icon name={icon} size={tab ? 24 : 16} /> : null}
          {iconOnly ? null : (
            <NativeText style={{ color: ink, fontSize: tab ? scale.xs : scale.md, fontWeight: weights.medium }}>{text ?? label}</NativeText>
          )}
          {badge ? <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{badge}</NativeText> : null}
          {iconOnly || tab ? null : <Icon name={props.side === "top" ? "chevronUp" : "chevronDown"} size={14} />}
        </InkContext.Provider>
      </Pressable>
      {open ? (
        <PopupSheet title={label} onClose={close} header={header ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{header}</NativeText> : undefined}>
          <View accessibilityLabel={label}>
            {groups.map((group) => (
              <View key={group.id} accessibilityLabel={group.label ?? label}>
                {group.label ? <GroupHeading>{group.label}</GroupHeading> : null}
                {group.items.map((item) => (
                  <Row
                    key={item.id}
                    role="menuitem"
                    label={item.label}
                    detail={item.detail}
                    hint={item.hint}
                    icon={item.icon}
                    checked={item.checked}
                    disabled={item.disabled}
                    danger={item.danger}
                    onPress={() => pick(item)}
                  />
                ))}
              </View>
            ))}
          </View>
        </PopupSheet>
      ) : null}
    </>
  );
}

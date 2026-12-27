import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Animated, Easing, Pressable, Text as NativeText, TextInput, View, type LayoutChangeEvent } from "react-native";
import { useT } from "../i18n";
import { app, borderWidth, radius, space, target } from "../tokens/tokens";
import { Icon, type IconName } from "./icons";
import { usePending } from "./pending";
import { InkContext, MONO, size as scale, useColors, useReduceMotion, weight as weights } from "./theme";
import { SpinnerRing } from "./spinner";
import { ChangeContext } from "./window";

/** At the foot of a sheet, and of a question on a phone, a button is as wide as the foot, higher and rounder. */
export const FootContext = createContext(false);

export interface ButtonProps {
  label: string;
  /** onPress, not onClick: the same name as React Native's Pressable. A promise it returns keeps the button busy
   * until it settles. */
  onPress: () => unknown;
  variant?: "primary" | "secondary" | "ghost" | "danger" | "link" | undefined;
  size?: "md" | "sm" | undefined;
  icon?: IconName | undefined;
  /** Show only the icon; the label stays as its accessible name. */
  iconOnly?: boolean | undefined;
  disabled?: boolean | undefined;
  /** The action runs: a spinner shows on the button, it takes no second press and it keeps its width. A label
   * that gets longer while it runs ("Stop" to "Stopping...") is the name read out; the words on it stay. */
  busy?: boolean | undefined;
  /** A toggle: whether it is on. */
  pressed?: boolean | undefined;
  /** A menu or a dialog opens from it. */
  popup?: "menu" | "dialog" | undefined;
  fill?: boolean | undefined;
  /** What the action is about, for a screen reader when the label alone would repeat down a list:
   * the name read out is "<label> <context>". The visible text stays the label. */
  context?: string | undefined;
}

export function Button({
  label,
  onPress,
  variant = "primary",
  size = "md",
  icon,
  iconOnly = false,
  disabled = false,
  busy = false,
  pressed,
  popup,
  fill = false,
  context,
}: ButtonProps) {
  const colors = useColors();
  const t = useT();
  const foot = useContext(FootContext);
  // The width the button has, and the one it had when it was pressed: what it keeps while the action runs.
  const width = useRef(0);
  const [pressedAs, setPressedAs] = useState<{ label: string; width: number } | null>(null);
  const [pending, track] = usePending();
  const working = busy || pending;
  const held = working ? pressedAs : null;
  const longer = held !== null && t(label).length > t(held.label).length;
  const words = longer ? held.label : label;
  const bare = !icon && !iconOnly;
  const filled = variant === "primary" || variant === "danger";
  const takes = useContext(ChangeContext);
  // Whether the button took a tap when the one that is on it began. A screen reader presses without a beginning.
  const began = useRef<boolean | null>(null);
  // The end of a tap comes before its press: a finger that slid off leaves nothing behind for the next press.
  const forget = () => queueMicrotask(() => (began.current = null));
  const press = () => {
    const counts = !filled || takes === null || (began.current ?? takes());
    began.current = null;
    if (working || disabled || !counts) {
      return;
    }
    setPressedAs({ label, width: width.current });
    track(onPress());
  };
  const measure = (event: LayoutChangeEvent) => {
    if (!working) {
      width.current = event.nativeEvent.layout.width;
    }
  };
  const off = disabled && !working;
  const quiet = variant === "ghost" || variant === "link";
  const fillColor = (active: boolean): string => {
    if (off && filled) {
      return colors.bg.hover;
    }
    switch (variant) {
      case "primary":
        return active ? colors.action.primaryActive : colors.action.primary;
      case "danger":
        return active ? colors.action.dangerActive : colors.action.danger;
      case "ghost":
        return active ? colors.bg.hover : "transparent";
      case "link":
        return "transparent";
      default:
        return pressed ? colors.bg.highlight : active ? colors.action.secondaryActive : colors.action.secondary;
    }
  };
  const ink = off ? (filled ? colors.text.muted : colors.text.faint) : filled ? colors.text.onAction : variant === "link" ? colors.text.link : colors.text.default;
  const borderColor = quiet ? "transparent" : pressed ? colors.border.focus : filled ? (off ? colors.border.default : fillColor(false)) : colors.border.default;
  const name = context ? `${t(label)} ${t(context)}` : iconOnly || longer ? t(label) : undefined;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={name}
      accessibilityState={{ disabled: off, busy: working, selected: pressed }}
      accessibilityHint={popup ? (popup === "menu" ? "Opens a menu" : "Opens a dialog") : undefined}
      disabled={off}
      onPressIn={takes ? () => void (began.current = takes()) : undefined}
      onPressOut={takes ? forget : undefined}
      onPress={press}
      onLayout={measure}
      style={({ pressed: down }) => ({
        alignItems: "center",
        alignSelf: fill || foot ? "stretch" : "flex-start",
        backgroundColor: fillColor(down && !working),
        borderColor,
        borderRadius: foot ? radius.xl : radius.md,
        borderWidth: borderWidth.thin,
        flexDirection: "row",
        gap: space[2],
        justifyContent: variant === "link" ? "flex-start" : "center",
        minHeight: foot ? app.search : target.touch,
        minWidth: iconOnly ? target.touch : held && held.width > 0 ? held.width : undefined,
        opacity: off && !filled ? 0.65 : 1,
        paddingHorizontal: iconOnly ? 0 : size === "sm" ? space[3] : space[4],
      })}
    >
      <InkContext.Provider value={ink}>
        {working ? (
          <SpinnerRing size={bare ? 10 : 16} color={ink} />
        ) : icon ? (
          <Icon name={icon} size={16} />
        ) : null}
        {iconOnly ? null : (
          <NativeText
            style={{
              color: ink,
              flexShrink: 1,
              fontSize: size === "sm" ? scale.sm : scale.md,
              fontWeight: weights.medium,
              textDecorationLine: variant === "link" ? "underline" : "none",
            }}
          >
            {words}
          </NativeText>
        )}
      </InkContext.Provider>
    </Pressable>
  );
}

export interface FieldFrameProps {
  label: string;
  hint?: string | undefined;
  error?: string | undefined;
  compact?: boolean | undefined;
  children: (invalid: boolean) => ReactNode;
}

export function Field({ label, hint, error, compact, children }: FieldFrameProps) {
  const colors = useColors();
  return (
    <View style={{ flexShrink: 1, gap: space[1], minWidth: 0 }}>
      {compact ? null : (
        <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>{label}</NativeText>
      )}
      {children(Boolean(error))}
      {error ? (
        <View accessibilityLiveRegion="polite" style={{ alignItems: "flex-start", flexDirection: "row", gap: space[1] }}>
          <InkContext.Provider value={colors.status.danger}>
            <Icon name="alert" size={14} />
          </InkContext.Provider>
          <NativeText style={{ color: colors.status.danger, flexShrink: 1, fontSize: scale.sm }}>{error}</NativeText>
        </View>
      ) : null}
      {hint ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{hint}</NativeText> : null}
    </View>
  );
}

export interface TextFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string | undefined;
  hint?: string | undefined;
  error?: string | undefined;
  mono?: boolean | undefined;
  disabled?: boolean | undefined;
  readOnly?: boolean | undefined;
  /** Text before and after the value inside the field: a unit, a currency. */
  suffix?: string | undefined;
  icon?: IconName | undefined;
  inputMode?: "text" | "numeric" | "decimal" | "search" | "url" | undefined;
  autoComplete?: "off" | "one-time-code" | "name" | "url" | undefined;
  maxLength?: number | undefined;
  /** Larger type, for a code the person types or reads out. */
  large?: boolean | undefined;
  /** A toolbar field (a search): one control as high as its neighbours, its label hidden but still its name.
   * Say what it takes in the placeholder. */
  compact?: boolean | undefined;
}

export function TextField(props: TextFieldProps) {
  const { label, value, onChange, placeholder, hint, error, mono, disabled, readOnly, suffix, icon, large } = props;
  const colors = useColors();
  const [focused, setFocused] = useState(false);
  return (
    <Field label={label} hint={hint} error={error} compact={props.compact}>
      {(invalid) => (
        <View
          style={{
            alignItems: "center",
            backgroundColor: disabled ? colors.bg.raised : colors.bg.surface,
            borderColor: invalid ? colors.status.dangerFill : focused ? colors.border.focus : colors.border.strong,
            borderRadius: radius.md,
            borderWidth: focused ? borderWidth.focus : borderWidth.thin,
            flexDirection: "row",
            gap: space[2],
            minHeight: large ? target.touch + space[2] : target.touch,
            paddingHorizontal: focused ? space[3] - 1 : space[3],
          }}
        >
          {icon ? (
            <InkContext.Provider value={colors.text.muted}>
              <Icon name={icon} size={14} />
            </InkContext.Provider>
          ) : null}
          <TextInput
            accessibilityLabel={label}
            style={{
              color: disabled ? colors.text.muted : colors.text.default,
              flex: 1,
              fontFamily: mono ? MONO : undefined,
              fontSize: large ? scale.xl : mono ? scale.sm : scale.md,
              letterSpacing: large ? 1.2 : undefined,
              minHeight: target.touch,
              minWidth: 0,
              padding: 0,
            }}
            translate="no"
            value={value}
            placeholder={placeholder}
            placeholderTextColor={colors.text.muted}
            editable={!disabled && !readOnly}
            inputMode={props.inputMode}
            autoComplete={props.autoComplete ?? "off"}
            autoCorrect={false}
            autoCapitalize="none"
            spellCheck={false}
            maxLength={props.maxLength}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            onChangeText={onChange}
          />
          {suffix ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{suffix}</NativeText> : null}
        </View>
      )}
    </Field>
  );
}

export interface SegmentedProps {
  label: string;
  value: string;
  options: { value: string; label: string; disabled?: boolean }[];
  onChange: (value: string) => void;
  size?: "md" | "sm" | undefined;
}

/** A choice of a few, all visible: a radio group drawn as one bar. */
export function Segmented({ label, value, options, onChange, size = "md" }: SegmentedProps) {
  const colors = useColors();
  return (
    <View
      accessibilityRole="radiogroup"
      accessibilityLabel={label}
      style={{
        alignSelf: "flex-start",
        backgroundColor: colors.bg.raised,
        borderColor: colors.border.default,
        borderRadius: radius.md,
        borderWidth: borderWidth.thin,
        flexDirection: "row",
        gap: 2,
        padding: 2,
      }}
    >
      {options.map((option) => {
        const on = option.value === value;
        return (
          <Pressable
            key={option.value}
            accessibilityRole="radio"
            accessibilityState={{ checked: on, disabled: option.disabled ?? false }}
            disabled={option.disabled}
            onPress={() => onChange(option.value)}
            style={{
              alignItems: "center",
              backgroundColor: on ? colors.bg.surface : "transparent",
              borderColor: on ? colors.border.default : "transparent",
              borderRadius: radius.sm,
              borderWidth: borderWidth.thin,
              justifyContent: "center",
              minHeight: target.touch - 6,
              minWidth: target.touch,
              paddingHorizontal: size === "sm" ? space[2] : space[3],
            }}
          >
            <NativeText
              style={{
                color: option.disabled ? colors.text.faint : on ? colors.text.default : colors.text.muted,
                fontSize: scale.sm,
                fontWeight: weights.medium,
              }}
            >
              {option.label}
            </NativeText>
          </Pressable>
        );
      })}
    </View>
  );
}

export interface SwitchProps {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  hint?: string | undefined;
  disabled?: boolean | undefined;
}

/** The track and thumb of a switch: the drawing, shared with RowSwitch. */
export function Track({ checked, disabled, busy }: { checked: boolean; disabled?: boolean | undefined; busy?: boolean | undefined }) {
  const colors = useColors();
  return (
    <View
      style={{
        backgroundColor: checked ? colors.action.primary : colors.bg.hover,
        borderColor: checked ? colors.action.primary : colors.border.strong,
        borderRadius: radius.pill,
        borderWidth: borderWidth.thin,
        height: 22,
        justifyContent: "center",
        opacity: disabled ? 0.5 : 1,
        width: 38,
      }}
    >
      <View
        style={{
          alignItems: "center",
          alignSelf: checked ? "flex-end" : "flex-start",
          backgroundColor: checked ? colors.text.onAction : colors.text.muted,
          borderRadius: radius.pill,
          height: 14,
          justifyContent: "center",
          marginHorizontal: 3,
          width: 14,
        }}
      >
        {busy ? <SpinnerRing size={8} color={checked ? colors.action.primary : colors.bg.surface} /> : null}
      </View>
    </View>
  );
}

export function Switch({ label, checked, onChange, hint, disabled }: SwitchProps) {
  const colors = useColors();
  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityLabel={label}
      accessibilityHint={hint}
      accessibilityState={{ checked, disabled: disabled ?? false }}
      disabled={disabled}
      onPress={() => onChange(!checked)}
      style={{ alignItems: "center", flexDirection: "row", gap: space[3], minHeight: target.touch }}
    >
      <View style={{ alignItems: "center", justifyContent: "center", minWidth: target.touch }}>
        <Track checked={checked} disabled={disabled} />
      </View>
      <View style={{ flex: 1, gap: 2, minWidth: 0 }}>
        <NativeText style={{ color: colors.text.default, fontSize: scale.md }}>{label}</NativeText>
        {hint ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{hint}</NativeText> : null}
      </View>
    </Pressable>
  );
}

export interface CheckboxProps {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  hint?: string | undefined;
  disabled?: boolean | undefined;
  /** The label is hidden and stays the accessible name: a row selector in a table. */
  hideLabel?: boolean | undefined;
  /** The whole row or card the checkbox sits in is its target (a select mode): the checkbox takes the
   * size of a touch target on the app. Use with `hideLabel`; the row must be positioned. */
  fillRow?: boolean | undefined;
}

export function Checkbox({ label, checked, onChange, hint, disabled, hideLabel = false, fillRow = false }: CheckboxProps) {
  const colors = useColors();
  const box = (
    <View
      style={{
        alignItems: "center",
        backgroundColor: checked ? colors.action.primary : colors.bg.surface,
        borderColor: checked ? colors.action.primary : colors.border.strong,
        borderRadius: radius.sm,
        borderWidth: borderWidth.thin,
        height: 20,
        justifyContent: "center",
        opacity: disabled ? 0.5 : 1,
        width: 20,
      }}
    >
      {checked ? (
        <InkContext.Provider value={colors.text.onAction}>
          <Icon name="check" size={14} />
        </InkContext.Provider>
      ) : null}
    </View>
  );
  const common = {
    accessibilityRole: "checkbox" as const,
    accessibilityLabel: label,
    accessibilityHint: hint,
    accessibilityState: { checked, disabled: disabled ?? false },
    disabled,
    onPress: () => onChange(!checked),
  };
  if (fillRow) {
    // The checkbox is drawn at the start of the row; the press takes the whole of the positioned row it sits in.
    return (
      <View style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
        {box}
        <Pressable {...common} style={{ bottom: 0, left: 0, position: "absolute", right: 0, top: 0 }} />
      </View>
    );
  }
  return (
    <Pressable {...common} style={{ alignItems: "flex-start", flexDirection: "row", gap: space[3], minHeight: target.touch }}>
      <View style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: 24 }}>{box}</View>
      {hideLabel ? null : (
        <View style={{ flex: 1, gap: 2, justifyContent: "center", minHeight: target.touch, minWidth: 0 }}>
          <NativeText style={{ color: colors.text.default, fontSize: scale.md }}>{label}</NativeText>
          {hint ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{hint}</NativeText> : null}
        </View>
      )}
    </Pressable>
  );
}

export interface ProgressProps {
  label: string;
  /** 0 to 1; without it the bar is indeterminate. */
  value?: number | undefined;
  tone?: "accent" | "success" | "warning" | "danger" | undefined;
}

export function ProgressBar({ label, value, tone = "accent" }: ProgressProps) {
  const colors = useColors();
  const reduce = useReduceMotion();
  const determinate = value !== undefined;
  const [track, setTrack] = useState(0);
  const [slide] = useState(() => new Animated.Value(0));
  useEffect(() => {
    if (determinate || reduce) {
      return undefined;
    }
    const loop = Animated.loop(Animated.timing(slide, { toValue: 1, duration: 1400, easing: Easing.inOut(Easing.ease), useNativeDriver: true }));
    loop.start();
    return () => loop.stop();
  }, [determinate, reduce, slide]);
  const fill = { accent: colors.status.infoFill, success: colors.status.successFill, warning: colors.status.warningFill, danger: colors.status.dangerFill }[tone];
  const share = determinate ? Math.max(0, Math.min(1, value)) : 0.35;
  const barWidth = track * share;
  return (
    <View
      accessibilityRole="progressbar"
      accessibilityLabel={label}
      accessibilityValue={determinate ? { min: 0, max: 100, now: Math.round(value * 100) } : { min: 0, max: 100 }}
      onLayout={(event) => setTrack(event.nativeEvent.layout.width)}
      style={{ backgroundColor: colors.bg.hover, borderRadius: radius.pill, height: 6, overflow: "hidden" }}
    >
      <Animated.View
        testID="progress-bar"
        style={{
          backgroundColor: fill,
          borderRadius: radius.pill,
          height: 6,
          width: determinate ? `${share * 100}%` : barWidth,
          transform: determinate || reduce ? [] : [{ translateX: slide.interpolate({ inputRange: [0, 1], outputRange: [-barWidth, track] }) }],
        }}
      />
    </View>
  );
}

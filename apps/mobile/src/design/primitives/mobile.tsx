import { Fragment, useContext, useState, type ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, TextInput, View } from "react-native";
import { useT } from "../i18n";
import { app, borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { Button, Checkbox, FootContext } from "./controls";
import { useViewportWidth } from "./device";
import { useInCard, InGroupCardContext } from "./grouped";
import { Icon, type IconName } from "./icons";
import { KeyboardRoom } from "./keyboard";
import { useEdges } from "./safetop";
import { InRowContext, RowLine } from "./spoken";
import { InkContext, MONO, SCRIM, shadow, size as scale, useColors, useDensity, useDrawn, useHugeText, weight as weights } from "./theme";
import { longestWord, useTitleFit } from "./titlefit";
import { AppWindow, ChangePressable, ChangesWait, WindowPanel } from "./window";

// The pieces of the phone and tablet look: a labelled section, a grouped list of rows, a status dot with its word,
// the floating add button and search bar, and the sheet that is chosen from. A large page title is the Screen's own
// (`large`), the tab bar is the shell's.

export type DotTone = "success" | "warning" | "danger" | "info" | "muted";

/** Visually nothing, still read: the word of a dot that stands alone. */
function Hidden({ children }: { children: ReactNode }) {
  return <View style={{ height: 1, overflow: "hidden", position: "absolute", width: 1 }}>{children}</View>;
}

/** A state as a dot and its word. A muted state is a ring, so the shape differs too. `bare` draws the dot alone: only
 * in a row whose text beside it already says the word. The dot stands at the first line of the words. */
export function Dot({ tone, label, bare = false }: { tone: DotTone; label: ReactNode; bare?: boolean | undefined }) {
  const colors = useColors();
  const lineHeight = Math.round(app.context * 1.35);
  const firstLine = useDrawn(lineHeight);
  const inRow = useContext(InRowContext);
  const huge = useHugeText();
  // Two lines in a row; at a text so large that two would cut the time at the end, as many as the words need.
  const lines = inRow && !huge ? 2 : undefined;
  const fill = {
    success: colors.status.successFill,
    warning: colors.status.warningFill,
    danger: colors.status.dangerFill,
    info: colors.status.infoFill,
    muted: "transparent",
  }[tone];
  const mark = (
    <View
      accessible={false}
      style={{
        backgroundColor: fill,
        borderColor: tone === "muted" ? colors.text.faint : fill,
        borderRadius: radius.pill,
        borderWidth: tone === "muted" ? borderWidth.focus : 0,
        height: app.dot,
        width: app.dot,
      }}
    />
  );
  if (bare) {
    return (
      <View style={{ alignItems: "center", flexDirection: "row" }}>
        {mark}
        <Hidden>
          <NativeText>{label}</NativeText>
        </Hidden>
      </View>
    );
  }
  return (
    <View style={{ alignItems: "flex-start", flexDirection: "row", gap: space[2] }}>
      <View style={{ height: firstLine, justifyContent: "center" }}>{mark}</View>
      <NativeText numberOfLines={lines} style={{ color: colors.text.muted, flexShrink: 1, fontSize: app.context, lineHeight }}>
        {label}
      </NativeText>
    </View>
  );
}
Dot.boxed = true;

/** A row's muted line of several things, a dot between them; each is translated on its own. */
export function Parts({ items, separator = " · " }: { items: readonly ReactNode[]; separator?: string }) {
  const shown = items.filter(Boolean);
  return (
    <NativeText>
      {shown.map((item, at) => (
        <Fragment key={at}>
          {at > 0 ? separator : ""}
          {typeof item === "string" ? <NativeText>{item}</NativeText> : item}
        </Fragment>
      ))}
    </NativeText>
  );
}

/** A row's line of two marks side by side: a state and a badge. */
export function Inline({ children }: { children: ReactNode }) {
  return <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[1], columnGap: space[3] }}>{children}</View>;
}
Inline.boxed = true;

/** Our own mark of a bot: the first letter of its name. */
export function Monogram({ name }: { name: string }) {
  const colors = useColors();
  return (
    <View
      accessible={false}
      importantForAccessibility="no-hide-descendants"
      style={{ alignItems: "center", backgroundColor: colors.app.fill, borderRadius: radius.xl, height: app.lead, justifyContent: "center", width: app.lead }}
    >
      <NativeText translate="no" style={{ color: colors.text.default, fontSize: app.rowTitle, fontWeight: weights.bold }}>
        {Array.from(name.trim())[0]?.toUpperCase() ?? "?"}
      </NativeText>
    </View>
  );
}

export interface SectionProps {
  label: string;
  count?: number | undefined;
  /** At the end of the label: a way to the whole list. `context` finishes its name for a screen reader. */
  link?: { label: string; context?: string | undefined; onPress: () => void } | undefined;
  /** Beside the label: "Updated". */
  note?: ReactNode | undefined;
  headingLevel?: 2 | 3 | undefined;
  children: ReactNode;
}

export function Section({ label, count, link, note, children }: SectionProps) {
  const t = useT();
  const colors = useColors();
  const head = { color: colors.text.muted, fontSize: app.section, fontWeight: weights.medium } as const;
  return (
    <View style={{ minWidth: 0 }}>
      <View style={{ alignItems: "center", flexDirection: "row", gap: space[3], minHeight: target.touch, paddingLeft: space[5], paddingRight: space[3] }}>
        <NativeText accessibilityRole="header" style={head}>
          {label}
        </NativeText>
        {count === undefined ? null : <NativeText style={{ ...head, fontVariant: ["tabular-nums"] }}>{count}</NativeText>}
        {note}
        {link ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={link.context ? `${t(link.label)} ${t(link.context)}` : undefined}
            onPress={link.onPress}
            style={{ alignItems: "center", flexDirection: "row", marginLeft: "auto", minHeight: target.touch, minWidth: target.touch, paddingHorizontal: space[3] }}
          >
            <NativeText style={{ ...head, color: colors.text.link, fontWeight: undefined }}>
              {link.label}
            </NativeText>
          </Pressable>
        ) : null}
      </View>
      {children}
    </View>
  );
}

/** A card of the grouped look for what is not a list: placeholders, a few lines, a bar. */
export function GroupCard({ children }: { children: ReactNode }) {
  const colors = useColors();
  return (
    <View style={{ backgroundColor: colors.app.card, borderRadius: app.cardRadius, gap: space[3], minWidth: 0, padding: space[5] }}>
      <InGroupCardContext.Provider value>{children}</InGroupCardContext.Provider>
    </View>
  );
}

export interface GroupRow {
  id: string;
  /** The leading column: a status dot or a monogram. */
  lead?: ReactNode | undefined;
  /** The leading column holds a dot alone and is no wider than it. */
  slim?: boolean | undefined;
  /** One line, cut with an ellipsis. */
  title: string;
  mono?: boolean | undefined;
  /** One muted line. */
  second?: ReactNode | undefined;
  /** At most one more muted line. */
  meta?: ReactNode | undefined;
  /** The two muted lines may each take a second line, where cutting them would hide a fact. */
  wrap?: boolean | undefined;
  /** Under the row, outside its button: a line of figures. */
  below?: ReactNode | undefined;
  /** At the end: how long ago. */
  time?: string | undefined;
  /** A row that is read, not only opened: the time goes on the line of the title, and this at the end under it, in place of
   * the chevron. A bell when it waits for the person, or null. */
  mark?: ReactNode | undefined;
  /** At the end of a fact's row: its value. */
  value?: string | undefined;
  /** A control of its own at the end, outside the row's button. */
  action?: ReactNode | undefined;
  /** The whole row is the target. Its name is its own text, then `openLabel`. */
  onPress?: (() => void) | undefined;
  openLabel?: string | undefined;
  muted?: boolean | undefined;
  disabled?: boolean | undefined;
  /** The open one of a list beside its detail. */
  current?: boolean | undefined;
  /** In a list that is chosen from: the row is a choice, with a check mark on the chosen one. */
  checked?: boolean | undefined;
  /** In a list that several are picked from: a checkbox at the start, and the whole row ticks it. */
  pick?: { label: string; checked: boolean; disabled?: boolean | undefined; onChange: () => void } | undefined;
}

export function GroupList({ label, rows }: { label: string; rows: readonly GroupRow[] }) {
  const colors = useColors();
  const { rowMin, rowPad } = useDensity();
  const inCard = useInCard();
  const inset = inCard ? 0 : space[5];
  return (
    <View
      accessibilityRole="list"
      accessibilityLabel={label}
      style={{ backgroundColor: inCard ? "transparent" : colors.app.card, borderRadius: inCard ? 0 : app.cardRadius, minWidth: 0, overflow: "hidden" }}
    >
      {rows.map((row, at) => {
        const choice = row.checked !== undefined;
        const marked = row.mark !== undefined;
        const lead = row.pick || row.lead;
        // Where the text of a row starts: the hairline and what stands under the row line up with it.
        const textAt = lead ? inset + (row.slim && !row.pick ? app.dot : app.lead) + space[4] : inset;
        const time = row.time ? (
          <NativeText numberOfLines={1} style={{ color: colors.text.muted, fontSize: scale.sm }}>
            {row.time}
          </NativeText>
        ) : null;
        const title = (
          <NativeText
            numberOfLines={1}
            style={{
              color: row.muted ? colors.text.muted : colors.text.default,
              flex: marked ? 1 : undefined,
              fontFamily: row.mono ? MONO : undefined,
              fontSize: app.rowTitle,
              fontWeight: weights.medium,
              lineHeight: Math.round(app.rowTitle * 1.25),
            }}
          >
            {row.title}
          </NativeText>
        );
        const lines = (
          <>
            {row.second ? (
              <RowLine numberOfLines={row.wrap ? 2 : 1} style={{ color: colors.text.muted, fontSize: scale.md }}>
                {row.second}
              </RowLine>
            ) : null}
            {row.meta ? (
              <RowLine numberOfLines={row.wrap ? 2 : 1} style={{ color: colors.text.muted, fontSize: scale.sm }}>
                {row.meta}
              </RowLine>
            ) : null}
          </>
        );
        const content = (
          <>
            {row.pick ? (
              <View style={{ alignItems: "center", justifyContent: "center", width: app.lead }}>
                <Checkbox label={row.pick.label} hideLabel fillRow checked={row.pick.checked} disabled={row.pick.disabled} onChange={row.pick.onChange} />
              </View>
            ) : row.lead ? (
              <View style={{ alignItems: "center", justifyContent: "center", width: row.slim ? app.dot : app.lead }}>{row.lead}</View>
            ) : null}
            {marked ? (
              <View style={{ flex: 1, gap: 2, minWidth: 0 }}>
                <View style={{ alignItems: "baseline", flexDirection: "row", gap: space[3], minWidth: 0 }}>
                  {title}
                  {time}
                </View>
                <View style={{ alignItems: "center", flexDirection: "row", gap: space[3], minWidth: 0 }}>
                  <View style={{ flex: 1, gap: 2, minWidth: 0 }}>{lines}</View>
                  {row.mark}
                </View>
              </View>
            ) : (
              <View style={{ flex: 1, gap: 2, minWidth: 0 }}>
                {title}
                {lines}
              </View>
            )}
            {row.value ? <NativeText style={{ color: colors.text.muted, flexShrink: 1, fontSize: scale.md, maxWidth: "60%", textAlign: "right" }}>{row.value}</NativeText> : null}
            {marked ? null : time}
            {choice ? (
              <View style={{ alignItems: "center", justifyContent: "center", width: space[6] }}>{row.checked ? <Icon name="check" size={20} /> : null}</View>
            ) : row.onPress && !row.action && !marked ? (
              <InkContext.Provider value={colors.text.muted}>
                <Icon name="chevronRight" size={16} />
              </InkContext.Provider>
            ) : null}
            {row.openLabel ? <Hidden><NativeText>{`. ${row.openLabel}`}</NativeText></Hidden> : null}
          </>
        );
        const frame = {
          alignItems: "center",
          flex: 1,
          flexDirection: "row",
          gap: space[4],
          minHeight: rowMin,
          minWidth: 0,
          paddingBottom: rowPad,
          paddingLeft: inset,
          paddingRight: inCard ? 0 : space[4],
          paddingTop: rowPad,
        } as const;
        return (
          <View
            key={row.id}
            style={{ backgroundColor: row.current ? colors.app.fill : "transparent", minWidth: 0 }}
          >
            {at > 0 ? (
              <View accessible={false} style={{ backgroundColor: colors.app.line, height: borderWidth.thin, left: textAt, position: "absolute", right: 0, top: 0 }} />
            ) : null}
            <View style={{ alignItems: "center", flexDirection: "row", minWidth: 0 }}>
              {row.onPress || row.disabled ? (
                <ChangePressable
                  changes={choice}
                  accessibilityRole="button"
                  accessibilityState={{ disabled: row.disabled ?? false, selected: row.current ?? false, checked: choice ? row.checked : undefined }}
                  aria-pressed={choice ? row.checked : undefined}
                  aria-current={row.current ? "true" : undefined}
                  disabled={row.disabled}
                  onPress={row.onPress}
                  style={({ pressed }) => ({ ...frame, backgroundColor: pressed ? colors.app.fill : "transparent" })}
                >
                  {content}
                </ChangePressable>
              ) : (
                // Nothing to press: a screen reader still reads the row as one, its state with its name.
                <View accessible={!row.pick} style={frame}>{content}</View>
              )}
              {row.action ? <View style={{ paddingRight: space[4] }}>{row.action}</View> : null}
            </View>
            {row.below ? <View style={{ minWidth: 0, paddingBottom: space[3], paddingLeft: textAt, paddingRight: inCard ? 0 : space[5] }}>{row.below}</View> : null}
          </View>
        );
      })}
    </View>
  );
}

export interface ChoiceField {
  id: string;
  label: string;
  value: string;
  options: readonly { value: string; label: string }[];
  onChange: (value: string) => void;
}

/** A longer list of choices gets a search field. */
const LONG_CHOICE = 8;

/** The sheet of a list's filters and sort. One field: its choices, and a tap picks and closes. Several: a row for
 * each, which opens its choices; a tap there picks and goes back. */
export function ChoiceSheet({ title, fields, clear, onClose }: { title: string; fields: readonly ChoiceField[]; clear?: (() => void) | undefined; onClose: () => void }) {
  const single = fields.length === 1;
  const [open, setOpen] = useState<string | null>(single ? (fields[0]?.id ?? null) : null);
  const [query, setQuery] = useState("");
  const field = fields.find((item) => item.id === open);
  const leave = () => {
    setQuery("");
    setOpen(null);
  };
  if (!field) {
    return (
      <BottomSheet
        step="fields"
        title={title}
        onClose={onClose}
        done={onClose}
        footer={clear ? <Button variant="secondary" icon="close" label="Clear filters" onPress={clear} /> : undefined}
      >
        <GroupList
          label={title}
          rows={fields.map((item) => ({
            id: item.id,
            title: item.label,
            value: item.options.find((option) => option.value === item.value)?.label,
            onPress: () => setOpen(item.id),
          }))}
        />
      </BottomSheet>
    );
  }
  const wanted = query.trim().toLowerCase();
  const options = field.options.filter((option) => option.label.toLowerCase().includes(wanted));
  return (
    <BottomSheet
      step={`field ${field.id}`}
      title={field.label}
      onClose={onClose}
      back={single ? undefined : leave}
      done={single ? undefined : onClose}
      search={field.options.length > LONG_CHOICE ? { label: "Search", value: query, onChange: setQuery } : undefined}
    >
      <GroupList
        label={field.label}
        rows={options.map((option) => ({
          id: option.value,
          title: option.label,
          checked: option.value === field.value,
          onPress: () => {
            field.onChange(option.value);
            if (single) {
              onClose();
            } else {
              leave();
            }
          },
        }))}
      />
    </BottomSheet>
  );
}

/** The floating add button: only where the phone may create something. */
export function AddButton({ label, onPress }: { label: string; onPress: () => void }) {
  const colors = useColors();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint="Opens a dialog"
      onPress={onPress}
      onLongPress={onPress}
      style={{ alignItems: "center", backgroundColor: colors.status.infoFill, borderRadius: radius.pill, height: app.fab, justifyContent: "center", width: app.fab, ...shadow.popover }}
    >
      <InkContext.Provider value={colors.text.onAction}>
        <Icon name="plus" size={24} />
      </InkContext.Provider>
    </Pressable>
  );
}

export interface FloatingBarProps {
  search?: { label: string; value: string; onChange: (value: string) => void } | undefined;
  /** In place of the search: the same pill as a button that opens a sheet to search or start in. */
  open?: { label: string; onPress: () => void } | undefined;
  /** Left of the search: only where the screen has filters. */
  filter?: { label: string; on?: boolean | undefined; onPress: () => void } | undefined;
  add?: { label: string; onPress: () => void } | undefined;
}

/** A card held in a Screen's dock: what is picked and the button that acts on it. */
export function DockCard({ label, children }: { label: string; children: ReactNode }) {
  const colors = useColors();
  return (
    <View
      accessibilityRole="summary"
      accessibilityLabel={label}
      style={{
        backgroundColor: colors.app.card,
        borderColor: colors.app.line,
        borderRadius: app.cardRadius,
        borderWidth: borderWidth.thin,
        marginBottom: space[3],
        paddingHorizontal: space[5],
        paddingVertical: space[4],
        ...shadow.popover,
      }}
    >
      {children}
    </View>
  );
}

/** A search field of the grouped look: an icon and a text input that names itself. */
function SearchInput({ search, soft }: { search: { label: string; value: string; onChange: (value: string) => void; focus?: boolean | undefined }; soft?: boolean }) {
  const colors = useColors();
  return (
    <View
      style={{
        alignItems: "center",
        backgroundColor: soft ? colors.app.fill : colors.app.card,
        borderColor: colors.app.line,
        borderRadius: soft ? radius.xl : radius.pill,
        borderWidth: soft ? 0 : borderWidth.thin,
        flex: soft ? undefined : 1,
        flexDirection: "row",
        gap: space[3],
        minHeight: app.search,
        minWidth: 0,
        paddingHorizontal: space[5],
        ...(soft ? {} : shadow.popover),
      }}
    >
      <InkContext.Provider value={colors.text.muted}>
        <Icon name="search" size={18} />
      </InkContext.Provider>
      <TextInput
        accessibilityLabel={search.label}
        role="searchbox"
        autoFocus={search.focus}
        inputMode="search"
        returnKeyType="search"
        autoCorrect={false}
        autoCapitalize="none"
        placeholder={search.label}
        placeholderTextColor={colors.text.muted}
        value={search.value}
        onChangeText={search.onChange}
        style={{ color: colors.text.default, flex: 1, fontSize: scale.md, minHeight: target.touch, minWidth: 0, padding: 0 }}
      />
    </View>
  );
}

/** What floats above the tab bar: the filter button, the search pill and the add button. A Screen holds it as its
 * `dock`, so it stays in view while the list scrolls under it and the last row still scrolls clear. */
export function FloatingBar({ search, open, filter, add }: FloatingBarProps) {
  const colors = useColors();
  return (
    <View pointerEvents="box-none" style={{ alignItems: "center", alignSelf: "center", flexDirection: "row", gap: space[3], maxWidth: layout.sheet, width: "100%" }}>
      {filter ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={filter.label}
          accessibilityHint="Opens a dialog"
          accessibilityState={{ selected: filter.on ?? false }}
          onPress={filter.onPress}
          style={{
            alignItems: "center",
            backgroundColor: colors.app.card,
            borderColor: filter.on ? colors.status.infoFill : colors.app.line,
            borderRadius: radius.pill,
            borderWidth: borderWidth.thin,
            height: app.search,
            justifyContent: "center",
            width: app.search,
            ...shadow.popover,
          }}
        >
          <InkContext.Provider value={filter.on ? colors.status.info : colors.text.default}>
            <Icon name="sliders" size={22} />
          </InkContext.Provider>
        </Pressable>
      ) : null}
      {search ? (
        <SearchInput search={search} />
      ) : open ? (
        <Pressable
          accessibilityRole="button"
          accessibilityHint="Opens a dialog"
          onPress={open.onPress}
          style={{
            alignItems: "center",
            backgroundColor: colors.app.card,
            borderColor: colors.app.line,
            borderRadius: radius.pill,
            borderWidth: borderWidth.thin,
            flex: 1,
            flexDirection: "row",
            gap: space[3],
            minHeight: app.search,
            minWidth: 0,
            paddingHorizontal: space[5],
            ...shadow.popover,
          }}
        >
          <InkContext.Provider value={colors.text.muted}>
            <Icon name="search" size={18} />
          </InkContext.Provider>
          <NativeText numberOfLines={1} style={{ color: colors.text.muted, flexShrink: 1, fontSize: app.field }}>
            {open.label}
          </NativeText>
        </Pressable>
      ) : (
        <View style={{ flex: 1 }} />
      )}
      {add ? <AddButton {...add} /> : null}
    </View>
  );
}

export interface BottomSheetProps {
  title: string;
  subtitle?: string | undefined;
  onClose: () => void;
  /** The step before, when there are steps. */
  back?: (() => void) | undefined;
  /** "Done", when there are steps; without it a round Close. */
  done?: (() => void) | undefined;
  /** For a long list. `focus`: the sheet was opened to type in, so the field has the focus. */
  search?: { label: string; value: string; onChange: (value: string) => void; focus?: boolean | undefined } | undefined;
  /** Held under what scrolls: the main button. */
  footer?: ReactNode | undefined;
  /** False while what it asked for is on its way. */
  dismissible?: boolean | undefined;
  /** For a sheet of several steps: which one stands in it. The window stays and the content of a new step begins at its top.
   * A sheet of its own for each step would be a window that opens while the one before is taken away. */
  step?: string | undefined;
  children: ReactNode;
}

function Round({ label, icon, onPress, disabled }: { label: string; icon: IconName; onPress: () => void; disabled?: boolean | undefined }) {
  const colors = useColors();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: disabled ?? false }}
      disabled={disabled}
      onPress={onPress}
      style={{ alignItems: "center", backgroundColor: colors.app.fill, borderRadius: radius.pill, justifyContent: "center", minHeight: target.touch, minWidth: target.touch, opacity: disabled ? 0.5 : 1 }}
    >
      <Icon name={icon} size={20} />
    </Pressable>
  );
}

/** A sheet from the bottom to choose from: it slides up. It closes on its Close button, on a
 * press outside and on the back button. It is a window of its own, so it keeps clear of the device's edges itself, and
 * what it holds stays above an open keyboard. The space outside takes no focus: Android would mark it with a darker band. */
export function BottomSheet({ title, subtitle, onClose, back, done, search, footer, dismissible = true, step, children }: BottomSheetProps) {
  const colors = useColors();
  const edges = useEdges();
  const close = dismissible ? onClose : undefined;
  const huge = useHugeText();
  const t = useT();
  const doneSize = useDrawn(app.rowTitle);
  // Each side of the title keeps the room of its button, whatever the title needs, and both the same: so the title stays in the
  // middle. "Done" grows with the text.
  const side = done ? Math.max(target.touch, Math.ceil(longestWord(t("Done")) * doneSize)) : target.touch;
  const room = Math.min(useViewportWidth() - edges.left - edges.right, layout.sheet) - 2 * space[5];
  const fit = useTitleFit(title, app.sheetTitle, huge ? room : room - 2 * (side + space[3]));
  const words = (
    <View style={{ alignItems: "center", flexShrink: huge ? 0 : 1, minWidth: 0 }}>
      <NativeText accessibilityRole="header" maxFontSizeMultiplier={fit.maxFontSizeMultiplier} style={{ color: colors.text.default, fontSize: fit.fontSize, fontWeight: weights.bold, textAlign: "center" }}>
        {title}
      </NativeText>
      {subtitle ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, textAlign: "center" }}>{subtitle}</NativeText> : null}
    </View>
  );
  return (
    <AppWindow testID="bottom-sheet" motion="slide" onRequestClose={close} turns>
      <KeyboardRoom style={{ backgroundColor: SCRIM, flex: 1, justifyContent: "flex-end", paddingLeft: edges.left, paddingRight: edges.right, paddingTop: space[6] + edges.top }}>
        <Pressable accessible={false} focusable={false} testID="sheet-outside" onPress={close} style={{ flex: 1 }} />
        <WindowPanel
          accessibilityViewIsModal
          accessibilityLabel={title}
          style={{
            alignSelf: "center",
            backgroundColor: colors.app.page,
            borderTopLeftRadius: app.sheetRadius,
            borderTopRightRadius: app.sheetRadius,
            gap: space[3],
            maxHeight: "100%",
            maxWidth: layout.sheet,
            paddingBottom: space[5] + edges.bottom,
            paddingHorizontal: space[5],
            paddingTop: space[3],
            width: "100%",
            ...shadow.sheet,
          }}
        >
          <View accessible={false} style={{ alignSelf: "center", backgroundColor: colors.text.faint, borderRadius: radius.pill, height: app.grabHeight, opacity: 0.5, width: app.grabWidth }} />
          <View style={{ alignItems: "center", flexDirection: "row", gap: space[3] }}>
            <View style={{ alignItems: "flex-start", flex: 1, minWidth: side }}>{back ? <Round label="Back" icon="chevronLeft" onPress={back} /> : null}</View>
            {huge ? null : words}
            <View style={{ alignItems: "flex-end", flex: 1, minWidth: side }}>
              {done ? (
                <Pressable accessibilityRole="button" onPress={done} style={{ justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
                  <NativeText style={{ color: colors.text.link, fontSize: app.rowTitle, fontWeight: weights.medium }}>Done</NativeText>
                </Pressable>
              ) : (
                <Round label="Close" icon="close" onPress={onClose} disabled={!dismissible} />
              )}
            </View>
          </View>
          {/* At a huge text nothing fits beside the title: it goes under the buttons, and keeps its height when the rows need more. */}
          {huge ? words : null}
          {search ? <SearchInput key={`search ${step}`} search={search} soft /> : null}
          <ScrollView key={`content ${step}`} style={{ flexShrink: 1 }} contentContainerStyle={{ gap: space[4] }} keyboardShouldPersistTaps="handled">
            <ChangesWait step={step}>{children}</ChangesWait>
          </ScrollView>
          {footer ? (
            <View style={{ gap: space[3] }}>
              <FootContext.Provider value>
                <ChangesWait step={step}>{footer}</ChangesWait>
              </FootContext.Provider>
            </View>
          ) : null}
        </WindowPanel>
      </KeyboardRoom>
    </AppWindow>
  );
}

/** A full-width button of the grouped look: a bot's Chat. */
export function WideButton({ label, context, icon, disabled, onPress }: { label: string; context?: string | undefined; icon: IconName; disabled?: boolean | undefined; onPress: () => void }) {
  return <Button variant="primary" fill icon={icon} label={label} context={context} disabled={disabled} onPress={onPress} />;
}

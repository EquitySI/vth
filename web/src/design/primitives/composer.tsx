import { useEffect, useId, useLayoutEffect, useRef, useState, type ClipboardEvent, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useDevice } from "./device";
import { HarnessBadge } from "./harnessbadge";
import { Icon, type IconName } from "./icons";
import { returnFocus, useLayer } from "./layers";
import { Menu, type MenuGroup } from "./menu";
import css from "./composer.module.css";

// The composer of a chat (UX-05): one rounded container with the files on top, the text, and one row of tools; the
// follow-ups that wait above it and one muted line under it. A person's files never leave the browser here: a pasted
// or dropped file reaches the screen as its name, size and type (the mock keeps nothing else).

/** What the browser says about a file the person pasted, dropped or picked. */
// A list that scrolls takes the keyboard focus, so it can be read to its end without a pointer.
const scrollable = { tabIndex: 0 } as const;

export interface FileMeta {
  name: string;
  size: number;
  type: string;
}

const metaOf = (file: File): FileMeta => ({ name: file.name, size: file.size, type: file.type });

/** The text of the draft that is drawn as a chip: "Image #1", "@researcher". */
function chipPattern(chips: readonly string[]): RegExp | null {
  const words = chips.filter((chip) => chip !== "").map((chip) => chip.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  return words.length === 0 ? null : new RegExp(`(${words.join("|")})`, "g");
}

/** The draft, with the chips marked: drawn behind the text area, so the text itself stays an ordinary text. */
function Backdrop({ value, chips }: { value: string; chips: readonly string[] }) {
  const pattern = chipPattern(chips);
  if (pattern === null) {
    return null;
  }
  const parts = value.split(pattern);
  return (
    <>
      {parts.map((part, at) =>
        at % 2 === 1 ? (
          <mark key={`${at}-${part}`} className={css.chip}>
            {part}
          </mark>
        ) : (
          part
        ),
      )}
      {value.endsWith("\n") ? "\u200b" : null}
    </>
  );
}

export interface MentionItem {
  id: string;
  label: string;
  detail?: string | undefined;
  icon: IconName;
  /** A harness (`claude`, `agy`, ...): its badge is drawn in place of the icon. */
  badge?: string | undefined;
  /** What the row says in full when it is the highlighted one (the list keeps `detail` short). */
  help?: string | undefined;
  /** How it is typed: `/model <name>`. Shown with `help`. */
  usage?: string | undefined;
  /** The row cannot be run: `detail` says why. */
  disabled?: boolean | undefined;
}

export interface MentionGroup {
  id: string;
  label: string;
  items: MentionItem[];
}

export interface MentionProps {
  open: boolean;
  groups: MentionGroup[];
  /** What the list says when there is none. */
  empty: string;
  active: number;
  onActive: (index: number) => void;
  onPick: (id: string) => void;
  onClose: () => void;
  /** The list's name for a screen reader (default "Mention"). */
  label?: string | undefined;
  /** A muted line at the top of the list: "App commands". */
  header?: string | undefined;
  /** Tab: fill the row's words into the text without running it. Left out, Tab picks like Enter. */
  onComplete?: ((id: string) => void) | undefined;
}

export type SendMode = "send" | "queue" | "stop";

export interface ComposerBoxProps {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  disabled?: boolean | undefined;
  /** Enter, or the round button when it sends. */
  onSend: () => void;
  /** The agent is busy: the button is Stop, and Queue when something is typed. */
  running: boolean;
  /** There is something to send: text or a file that is ready. */
  canSend: boolean;
  onStop: () => void;
  /** Above the box: the follow-ups that wait. */
  queue?: ReactNode;
  /** In the box, above the text: the file tiles. */
  tiles?: ReactNode;
  /** The context-usage ring: at the start of the tools on a wide composer, at the end of the line under the box on a
   * narrow one and in the app, where the tools have no room for it. */
  usage?: ReactNode;
  /** The row of tools, at its start and at its end. */
  toolsStart?: ReactNode;
  toolsEnd?: ReactNode;
  /** Words in the text that are drawn as chips ("Image #1", "@researcher"). */
  chips?: readonly string[] | undefined;
  mention?: MentionProps | undefined;
  /** Files pasted into the text area or dropped over the chat. */
  onFiles?: ((files: FileMeta[]) => void) | undefined;
  /** The overlay "Drop to attach" is drawn from the start (the gallery). Drag and drop is the PC's alone. */
  dragging?: boolean | undefined;
  /** Under the box, at its start (the computer and the harness) and a hint that may follow it. */
  footnote?: string | undefined;
  hint?: string | undefined;
  /** A phone sends with the button: Enter is a new line. */
  enterSends?: boolean | undefined;
}

function Mention({ props, id }: { props: MentionProps; id: string }) {
  const { open, groups, empty, active, onActive, onPick } = props;
  if (!open) {
    return null;
  }
  // Where each group starts in the one list the arrow keys walk.
  const starts = groups.map((_group, at) => groups.slice(0, at).reduce((sum, group) => sum + group.items.length, 0));
  const flat = groups.flatMap((group) => group.items);
  const current = flat[active];
  return (
    <div className={css.mention}>
      {props.header ? (
        <div className={css.mentionHeader} id={`${id}-mention-head`}>
          {props.header}
        </div>
      ) : null}
      <div className={css.mentionList} role={flat.length > 0 ? "listbox" : undefined} aria-label={flat.length > 0 ? (props.label ?? "Mention") : undefined} id={`${id}-mention`}>
        {groups.every((group) => group.items.length === 0) ? <div className={css.mentionEmpty}>{empty}</div> : null}
        {groups.map((group, groupAt) =>
          group.items.length === 0 ? null : (
            <div key={group.id} role="group" aria-label={group.label === "" ? props.label : group.label}>
              {group.label === "" ? null : (
                <div className={css.mentionGroup} role="presentation">
                  {group.label}
                </div>
              )}
              {group.items.map((item, itemAt) => {
                const at = (starts[groupAt] ?? 0) + itemAt;
                return (
                  <div
                    key={item.id}
                    id={`${id}-mention-${at}`}
                    className={css.mentionItem}
                    role="option"
                    aria-selected={at === active}
                    aria-disabled={item.disabled || undefined}
                    data-active={at === active || undefined}
                    data-disabled={item.disabled || undefined}
                    tabIndex={-1}
                    onPointerMove={() => onActive(at)}
                    onPointerDown={(event) => event.preventDefault()}
                    onClick={() => (item.disabled ? undefined : onPick(item.id))}
                    onKeyDown={(event) => (event.key === "Enter" && !item.disabled ? onPick(item.id) : undefined)}
                  >
                    {item.badge ? <HarnessBadge harness={item.badge} size={20} /> : <Icon name={item.icon} size={14} />}
                    <span className={css.mentionLabel}>{item.label}</span>
                    {item.detail ? <span className={css.mentionDetail}>{item.detail}</span> : null}
                  </div>
                );
              })}
            </div>
          ),
        )}
      </div>
      {current?.help ? (
        <div className={css.mentionHelp} id={`${id}-mention-help`}>
          <span>{current.help}</span>
          {current.usage ? (
            <code className={css.mentionUsage} translate="no" dir="ltr">
              {current.usage}
            </code>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/** The box, the queue above it and the line under it. Enter sends and Shift+Enter starts a line (a phone's Enter is a
 * line); Escape stops a running turn. A file dropped anywhere over the chat is attached. */
export function ComposerBox(props: ComposerBoxProps) {
  const { value, onChange, placeholder, disabled, onSend, running, canSend, onStop, queue, tiles, usage, toolsStart, toolsEnd, chips = [], mention, onFiles, footnote, hint } = props;
  const { platform } = useDevice();
  const root = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const backdrop = useRef<HTMLDivElement>(null);
  const enterSends = props.enterSends ?? platform === "pc";
  const [over, setOver] = useState(false);
  const [frame, setFrame] = useState<{ top: number; left: number; width: number; height: number } | null>(null);
  const dragging = (props.dragging ?? false) || over;
  const listening = onFiles !== undefined && platform === "pc" && !disabled;
  const mentionId = useId();
  // Only a list that has a row is a listbox; "Nothing matches" is a line of text, not an empty list.
  const listed = mention?.open === true && mention.groups.some((group) => group.items.length > 0);

  useLayoutEffect(() => {
    const area = field.current;
    if (area) {
      area.style.height = "auto";
      area.style.height = `${area.scrollHeight}px`;
    }
  }, [value]);

  // The chat the overlay covers is the page or the dock the composer sits in.
  useLayoutEffect(() => {
    const surface = root.current?.closest("main, section");
    if (!dragging || !surface) {
      setFrame(null);
      return;
    }
    const rect = surface.getBoundingClientRect();
    setFrame({ top: rect.top, left: rect.left, width: rect.width, height: rect.height });
  }, [dragging]);

  // The `@` menu closes on Escape (the layer stack, layers.ts) and on a press outside the composer; the focus stays in,
  // or goes back to, the text.
  const mentionOpen = mention?.open === true;
  const closeMention = mention?.onClose;
  useLayer(mentionOpen, { onEscape: () => closeMention?.() });
  useEffect(() => {
    if (!mentionOpen || !closeMention) {
      return undefined;
    }
    const outside = (event: Event) => {
      if (!root.current?.contains(event.target as Node)) {
        closeMention();
        returnFocus(field.current);
      }
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [mentionOpen, closeMention]);

  useEffect(() => {
    if (!listening) {
      return undefined;
    }
    let depth = 0;
    const hasFiles = (event: DragEvent) => event.dataTransfer?.types.includes("Files") === true;
    const enter = (event: DragEvent) => {
      if (hasFiles(event)) {
        depth += 1;
        setOver(true);
      }
    };
    const leave = (event: DragEvent) => {
      if (hasFiles(event)) {
        depth = Math.max(0, depth - 1);
        if (depth === 0) {
          setOver(false);
        }
      }
    };
    const dragover = (event: DragEvent) => {
      if (hasFiles(event)) {
        event.preventDefault();
      }
    };
    const drop = (event: DragEvent) => {
      if (!hasFiles(event)) {
        return;
      }
      event.preventDefault();
      depth = 0;
      setOver(false);
      onFiles(Array.from(event.dataTransfer?.files ?? [], metaOf));
    };
    document.addEventListener("dragenter", enter);
    document.addEventListener("dragleave", leave);
    document.addEventListener("dragover", dragover);
    document.addEventListener("drop", drop);
    return () => {
      document.removeEventListener("dragenter", enter);
      document.removeEventListener("dragleave", leave);
      document.removeEventListener("dragover", dragover);
      document.removeEventListener("drop", drop);
    };
  }, [listening, onFiles]);

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (mention?.open) {
      const count = mention.groups.reduce((sum, group) => sum + group.items.length, 0);
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (count > 0) {
          // A row that cannot be run is passed over.
          const flat = mention.groups.flatMap((group) => group.items);
          const by = event.key === "ArrowDown" ? 1 : -1;
          let next = (mention.active + by + count) % count;
          for (let tried = 0; tried < count && flat[next]?.disabled; tried += 1) {
            next = (next + by + count) % count;
          }
          mention.onActive(next);
        }
        return;
      }
      if ((event.key === "Enter" || event.key === "Tab") && !event.nativeEvent.isComposing) {
        const flat = mention.groups.flatMap((group) => group.items);
        const picked = flat[mention.active];
        if (picked) {
          event.preventDefault();
          if (!picked.disabled) {
            (event.key === "Tab" ? (mention.onComplete ?? mention.onPick) : mention.onPick)(picked.id);
          }
          return;
        }
      }
    }
    if (event.key === "Escape" && running) {
      event.preventDefault();
      onStop();
      return;
    }
    if (enterSends && event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (canSend && !disabled) {
        onSend();
      }
    }
  };

  const onPaste = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    const files = Array.from(event.clipboardData.files, metaOf);
    if (onFiles && files.length > 0) {
      event.preventDefault();
      onFiles(files);
    }
  };

  const typed = canSend && running;
  return (
    <div className={css.composer} ref={root} data-platform={platform}>
      {queue}
      <div className={css.box} data-disabled={disabled || undefined}>
        {/* A list of many files scrolls, so a keyboard has to reach it. */}
        {tiles ? (
          <div className={css.tiles} role="group" aria-label="Files" {...scrollable}>
            {tiles}
          </div>
        ) : null}
        <div className={css.text}>
          <div ref={backdrop} className={css.backdrop} aria-hidden="true" translate="no">
            <Backdrop value={value} chips={chips} />
          </div>
          <textarea
            ref={field}
            className={css.field}
            aria-label="Message"
            dir="auto"
            rows={1}
            value={value}
            placeholder={placeholder}
            disabled={disabled}
            role={listed ? "combobox" : undefined}
            aria-expanded={listed ? true : undefined}
            aria-controls={listed ? `${mentionId}-mention` : undefined}
            aria-describedby={mention?.open && mention.header ? `${mentionId}-mention-head` : undefined}
            aria-activedescendant={listed ? `${mentionId}-mention-${mention?.active ?? 0}` : undefined}
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={onKeyDown}
            onPaste={onPaste}
            onScroll={(event) => {
              if (backdrop.current) {
                backdrop.current.scrollTop = event.currentTarget.scrollTop;
              }
            }}
          />
        </div>
        <div className={css.tools}>
          <div className={css.toolsStart}>
            {toolsStart}
            {usage ? <span className={css.usageTools}>{usage}</span> : null}
          </div>
          <div className={css.toolsEnd}>
            {toolsEnd}
            <span className={css.go}>
              {typed ? (
                <button type="button" className={css.queue} data-touch={platform === "app" || undefined} aria-label="Queue" disabled={disabled} onClick={onSend}>
                  <span className={css.queueWide} aria-hidden="true">
                    <Icon name="plus" size={14} />
                  </span>
                  <span className={css.queueNarrow} aria-hidden="true">
                    <Icon name="clock" size={16} />
                  </span>
                  <span className={css.queueWord}>Queue</span>
                </button>
              ) : null}
              <button
                type="button"
                className={css.send}
                data-touch={platform === "app" || undefined}
                data-mode={running ? "stop" : "send"}
                aria-label={running ? "Stop" : "Send"}
                title={running ? "Stop (Esc)" : "Send"}
                disabled={running ? false : !canSend || disabled}
                onClick={running ? onStop : onSend}
              >
                <Icon name={running ? "stop" : "arrowUp"} size={16} />
              </button>
            </span>
          </div>
        </div>
        {mention ? <Mention props={mention} id={mentionId} /> : null}
      </div>
      {footnote || hint || usage ? (
        <p className={css.footnote}>
          {footnote ? (
            <span className={css.where} translate="no">
              <Icon name="server" size={14} />
              <span>{footnote}</span>
            </span>
          ) : null}
          {hint ? <span className={css.hint}>{hint}</span> : null}
          {usage ? <span className={css.usageFoot}>{usage}</span> : null}
        </p>
      ) : null}
      {dragging && frame
        ? createPortal(
            <div className={css.drop} style={frame} role="status">
              <Icon name="upload" size={24} />
              <span>Drop to attach</span>
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}

export interface ContextSwitchProps {
  on: boolean;
  onChange: (on: boolean) => void;
  /** The page the switch refers to (`?context=`): its title text. */
  page: string | null;
  disabled?: boolean | undefined;
}

/** "Page context", on or off: whether the open page is sent in the background with the next message. */
export function ContextSwitch({ on, onChange, page, disabled }: ContextSwitchProps) {
  const { platform } = useDevice();
  const title = page ? `Page context: ${page}` : "Page context";
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label="Page context"
      title={title}
      className={css.context}
      data-touch={platform === "app" || undefined}
      disabled={disabled}
      onClick={() => onChange(!on)}
    >
      <Icon name="link" size={14} />
      <span className={css.contextWord}>Page context</span>
      <span className={css.track} aria-hidden="true">
        <span className={css.thumb} />
      </span>
    </button>
  );
}

export interface UsageRingProps {
  /** 0 to 1. */
  value: number;
  /** "54.5k of 400k tokens used". */
  text: string;
  /** The tooltip is drawn from the start (the gallery). */
  open?: boolean | undefined;
}

const RING = 2 * Math.PI * 7;

/** How much of the model's context the chat uses: a ring and, over it, the line that says it in words. */
export function UsageRing({ value, text, open = false }: UsageRingProps) {
  const { platform } = useDevice();
  const [shown, setShown] = useState(false);
  const tone = value >= 0.95 ? "danger" : value >= 0.8 ? "warning" : "normal";
  // The tip is a hint: Escape puts it away without taking the focus from the ring (layers.ts).
  useLayer(shown, { onEscape: () => setShown(false) });
  return (
    <span className={css.ringBox}>
      <button
        type="button"
        className={css.ring}
        aria-label={`Context used: ${text}`}
        data-tone={tone}
        data-touch={platform === "app" || undefined}
        onFocus={() => setShown(true)}
        onBlur={() => setShown(false)}
        onPointerEnter={() => setShown(true)}
        onPointerLeave={() => setShown(false)}
      >
        <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" focusable="false">
          <circle cx="9" cy="9" r="7" className={css.ringTrack} />
          <circle cx="9" cy="9" r="7" className={css.ringValue} strokeDasharray={`${RING * Math.min(1, Math.max(0, value))} ${RING}`} transform="rotate(-90 9 9)" />
        </svg>
      </button>
      {shown || open ? (
        <span className={css.ringTip} role="tooltip" aria-hidden="true">
          {text}
        </span>
      ) : null}
    </span>
  );
}

export interface AttachMenuProps {
  groups: MenuGroup[];
  /** The item that opens the browser's file chooser is "upload"; any other id is the screen's. */
  onPick: (id: string) => void;
  onFiles: (files: FileMeta[]) => void;
  disabled?: boolean | undefined;
  defaultOpen?: boolean | undefined;
}

/** The + of the composer: Upload a file (the browser's chooser) and what the app has to attach. */
export function AttachMenu({ groups, onPick, onFiles, disabled, defaultOpen }: AttachMenuProps) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <Menu
        label="Attach"
        icon="plus"
        iconOnly
        look="ghost"
        side="top"
        groups={groups}
        disabled={disabled}
        defaultOpen={defaultOpen}
        onPick={(id) => (id === "upload" ? input.current?.click() : onPick(id))}
      />
      <input
        ref={input}
        type="file"
        multiple
        hidden
        tabIndex={-1}
        aria-hidden="true"
        onChange={(event) => {
          onFiles(Array.from(event.target.files ?? [], metaOf));
          event.target.value = "";
        }}
      />
    </>
  );
}

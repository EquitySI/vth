import { useState, type ReactNode } from "react";
import { ComposerBox, type FileMeta, type MentionProps } from "../../design/primitives";
import css from "./SlashComposer.module.css";
import { completionOf, pickOf, slashMenu, type SlashContext, type SlashName } from "./slash";

// The composer of Chat and of the Agent Dock with the `/` menu (UX-08j, design chat-composer): the design's composer box,
// whose list the arrow keys walk and Enter or Tab picks from. A command that takes an argument fills the draft
// (`/harness `) and lists its choices; picking one runs it, and the draft is emptied. A word that is not a command is sent
// to the harness as text. The composer of Chat (Composer.tsx) adds the follow-ups that wait, the files, the `@` menu,
// the model popover and the usage ring through the optional props; the Agent Dock leaves them out.

export interface SlashComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  /** A reply is being written: with `onStop` the round button stops it, without it Send waits. */
  running: boolean;
  onStop?: (() => void) | undefined;
  placeholder: string;
  disabled?: boolean | undefined;
  sendDisabled?: boolean | undefined;
  /** In the box, above the text: the page that goes with the message. */
  chips?: ReactNode | undefined;
  /** Above the box: the length counter and what a command did. */
  note?: ReactNode | undefined;
  /** The start of the bottom row: Attach and the harness, model and effort pickers. */
  tools?: ReactNode | undefined;
  footnote?: string | undefined;
  /** After the footnote: why the composer waits, or that the open page goes along. */
  hint?: string | undefined;
  /** What the menu reads; null draws no menu (the app). */
  slash: SlashContext | null;
  /** A command was picked with its argument ("" when it takes none). */
  onCommand: (name: SlashName, arg: string) => void;
  /** Above the note: the follow-ups that wait. */
  above?: ReactNode | undefined;
  /** The end of the bottom row: the harness, the model popover and the Page context switch. */
  toolsEnd?: ReactNode | undefined;
  /** The context-usage ring. */
  usage?: ReactNode | undefined;
  /** Words of the text drawn as chips: "Image #1", "@researcher". */
  words?: readonly string[] | undefined;
  /** The `@` menu, drawn when the `/` menu is not. */
  mention?: MentionProps | undefined;
  /** Files pasted, dropped or picked. */
  onFiles?: ((files: FileMeta[]) => void) | undefined;
  /** While a reply this client can stop is written, Send queues what is typed. */
  queues?: boolean | undefined;
  /** Something is still on its way (a file): Send waits, and Queue too. */
  waiting?: boolean | undefined;
}

const NOTHING = (): void => undefined;

export function SlashComposer(props: SlashComposerProps) {
  const { value, onChange, slash, onCommand, disabled } = props;
  // Escape puts the menu away until the text changes.
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const menu = slash && !disabled ? slashMenu(value, slash) : null;
  const items = menu?.items ?? [];
  // The highlight starts on the first row that can be run.
  const firstRunnable = items.findIndex((entry) => !entry.disabled);
  const shown = Math.min(items[active]?.disabled && firstRunnable >= 0 ? firstRunnable : active, Math.max(0, items.length - 1));
  const setDraft = (draft: string) => {
    setActive(0);
    onChange(draft);
  };
  const pick = (id: string) => {
    const picked = pickOf(id);
    if (picked?.type === "draft") {
      setDraft(picked.draft);
    } else if (picked) {
      setDraft("");
      onCommand(picked.name, picked.arg);
    }
  };
  const slashMention: MentionProps | undefined =
    menu && dismissed !== value
      ? {
          open: true,
          label: menu.label,
          header: menu.header,
          groups: [{ id: "slash", label: "", items: items.map((entry) => ({ id: entry.id, label: entry.label, icon: entry.icon, detail: entry.detail, badge: entry.badge, help: entry.help, usage: entry.usage, disabled: entry.disabled })) }],
          empty: menu.empty,
          active: shown,
          onActive: setActive,
          onPick: pick,
          onComplete: (id) => {
            const draft = completionOf(id);
            if (draft !== null) {
              setDraft(draft);
            }
          },
          onClose: () => setDismissed(value),
        }
      : undefined;
  const mention = slashMention ?? props.mention;
  // A turn this client cannot stop (another device's) leaves Send waiting, as before.
  const stoppable = props.running && props.onStop !== undefined;
  const free = !props.running || (props.queues === true && stoppable);
  const ready = !disabled && !props.sendDisabled && props.waiting !== true && free && value.trim() !== "";
  const above = props.above && props.note ? (
    <>
      {props.above}
      {props.note}
    </>
  ) : (props.above ?? props.note);
  return (
    <div className={css.slash}>
      <ComposerBox
        value={value}
        onChange={setDraft}
        onSend={props.onSend}
        running={stoppable}
        canSend={ready}
        onStop={props.onStop ?? NOTHING}
        placeholder={props.placeholder}
        disabled={disabled}
        queue={above ?? undefined}
        tiles={props.chips ?? undefined}
        toolsStart={props.tools ?? undefined}
        toolsEnd={props.toolsEnd ?? undefined}
        usage={props.usage ?? undefined}
        chips={props.words}
        mention={mention}
        onFiles={props.onFiles}
        footnote={props.footnote}
        hint={props.hint}
      />
    </div>
  );
}

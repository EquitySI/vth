import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { chatReasoning } from "../../api/chat";
import type { ChatBotChoice, ChatTurnState, HarnessChoice, PageContextChoice } from "../../design/contract/chat";
import {
  AttachMenu,
  AttachTile,
  Badge,
  ContextChip,
  ContextSwitch,
  HarnessBadge,
  ModelPicker,
  QueueList,
  Select,
  Stack,
  Text,
  UsageRing,
  type FileMeta,
  type MentionGroup,
  type MentionProps,
  type MenuGroup,
} from "../../design/primitives";
import { toErrorView } from "../shared/resource";
import { modelDetailsOf, type AddedFile } from "./client";
import {
  addFiles,
  afterTurn,
  bytesText,
  canSend,
  chipsOf,
  editQueued,
  fixOf,
  insertMention,
  mentionOptions,
  mentionQuery,
  nextName,
  patchFile,
  refusalOf,
  removeFile,
  retryFile,
  storedName,
  storedNames,
  stripMention,
  usageOf,
  type ComposerFile,
  type OutgoingMessage,
  type QueueHold,
  type QueuedMessage,
} from "./composerModel";
import { SlashComposer } from "./SlashComposer";
import type { SlashContext, SlashName } from "./slash";

// The composer of Chat (UX11-39, design chat-composer): the `/` menu of SlashComposer with, on the PC, Attach (Upload a
// file, a run or a dataset), files dropped or pasted, each a tile that uploads with `chat files add`, the `@` menu,
// the follow-ups queued while the agent answers (edit, remove, Send now, paused by Stop), the harness, the model popover
// with search and Effort, the Page context switch and the context-usage ring. A command of the `/` menu answers with a
// chip of the line it ran. A file goes only to `chat files add`; the message names it with `chat send --file`.

/** The harness's own model and level. */
const DEFAULT = "default";
/** A name the PC holds with other bytes is tried again as `-2`, `-3`... up to this. */
const NAME_TRIES = 5;

export interface ComposerProps {
  author: string;
  draft: string;
  onDraft: (value: string) => void;
  onSend: (message?: OutgoingMessage) => void;
  /** This window's turn is written: Stop ends it, and what is sent waits in the queue. */
  live: boolean;
  /** A reply is written, here or on another device. */
  running: boolean;
  /** How the turn of the chat stands: a turn that failed or was stopped holds the queue. */
  turnState: ChatTurnState;
  onStop?: (() => void) | undefined;
  /** `chat files add`; left out, no file can be attached. */
  onUpload?: ((name: string, base64: string) => Promise<AddedFile>) | undefined;
  /** The PC draws the tools; the phone and the tablet have the text and Send. */
  pc: boolean;
  /** The agent is off: its tools are too. */
  off: boolean;
  harnesses: readonly HarnessChoice[];
  engine: { harness: string; model: string };
  level: string;
  onEngine: (value: string) => void;
  onReasoning: (value: string) => void;
  bots: readonly ChatBotChoice[];
  pageContexts: readonly PageContextChoice[];
  /** The page attached to the next message. */
  context: string | null;
  onContext: (address: string | null) => void;
  onNavigate: (address: string) => void;
  /** Tokens the chat's last turn used, for the ring; null when the harness did not tell. */
  usedTokens: number | null;
  slash: SlashContext | null;
  onCommand: (name: SlashName, arg: string) => void;
  /** What the last app command said. */
  ran: string | null;
  placeholder: string;
  disabled: boolean;
  sendDisabled: boolean;
  /** The length counter and the other lines above the box. */
  notes: readonly ReactNode[];
  footnote: string;
  /** Drawn open from the start: the Attach menu. */
  openAttach?: boolean | undefined;
}

/** A file's bytes in base64, as `chat files add --base64` reads them. */
export function readBase64(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result);
      resolve(url.slice(url.indexOf(",") + 1));
    };
    reader.onerror = () => reject(reader.error ?? new Error("The file could not be read."));
    reader.readAsDataURL(file);
  });
}

/** "Upload a file", then the runs and datasets a message can carry as its page. */
export function attachMenuGroups(choices: readonly PageContextChoice[], attached: string | null, upload: boolean): MenuGroup[] {
  const of = (kind: PageContextChoice["kind"], label: string, icon: "runs" | "database"): MenuGroup[] => {
    const items = choices.filter((item) => item.kind === kind).map((item) => ({ id: item.url, label: item.label, detail: item.detail, icon, disabled: item.url === attached }));
    return items.length > 0 ? [{ id: kind, label, items }] : [];
  };
  return [...(upload ? [{ id: "file", items: [{ id: "upload", label: "Upload a file", icon: "upload" as const }] }] : []), ...of("run", "A run", "runs"), ...of("dataset", "A dataset", "database")];
}

/** The `@` menu: the agents that are on, then (PC) the runs and datasets a message can carry. */
export function mentionGroups(draft: string, bots: readonly ChatBotChoice[], refs: readonly PageContextChoice[]): MentionGroup[] | null {
  const query = mentionQuery(draft);
  if (query === null) {
    return null;
  }
  const found = mentionOptions(query, bots, refs);
  return [
    { id: "agents", label: "Agents", items: found.agents.map((agent) => ({ id: `agent:${agent.id}`, label: agent.label, detail: `@${agent.id}`, icon: "bot" as const })) },
    {
      id: "refs",
      label: "Runs and datasets of this app",
      items: found.refs.map((ref) => ({ id: `ref:${ref.url}`, label: ref.label, detail: ref.detail, icon: ref.kind === "run" ? ("runs" as const) : ("database" as const) })),
    },
  ];
}

const capital = (word: string): string => (word === "" ? word : `${word.charAt(0).toUpperCase()}${word.slice(1)}`);

function ModelChip(props: { harness: HarnessChoice | undefined; engine: { harness: string; model: string }; level: string; onEngine: (value: string) => void; onReasoning: (value: string) => void; disabled: boolean }) {
  const { engine, level } = props;
  const asked = engine.model === DEFAULT ? "" : engine.model;
  const levels = useQuery({
    queryKey: ["chat-reasoning", engine.harness, asked],
    queryFn: () => chatReasoning(engine.harness, asked || undefined),
    enabled: engine.harness !== "",
    staleTime: 60_000,
  });
  const items = levels.data?.items ?? [];
  const details = modelDetailsOf(props.harness);
  const ids = props.harness?.models.includes(engine.model) ? props.harness.models : [...(props.harness?.models ?? [DEFAULT]), engine.model];
  const rows = ids.map((id) => {
    const detail = details.find((entry) => entry.id === id);
    return { id, name: id === DEFAULT ? "Default" : (detail?.name ?? id), note: id === DEFAULT ? "The harness picks" : (detail?.note ?? ""), hasLevels: items.length > 0 };
  });
  const current = rows.find((row) => row.id === engine.model);
  return (
    <ModelPicker
      modelText={current?.name ?? engine.model}
      levelText={level === "" ? null : capital(level)}
      models={rows}
      model={engine.model}
      levels={items.length > 0 ? [{ value: "", label: "Default" }, ...items.map((entry) => ({ value: entry, label: capital(entry) }))] : []}
      level={level}
      onModel={(id) => props.onEngine(`${engine.harness}:${id}`)}
      onLevel={props.onReasoning}
      disabled={props.disabled}
    />
  );
}

export function Composer(props: ComposerProps) {
  const { draft, onDraft, live, pc } = props;
  const [files, setFiles] = useState<ComposerFile[]>([]);
  const [queue, setQueue] = useState<QueuedMessage[]>([]);
  const [hold, setHold] = useState<QueueHold>(null);
  const [now, setNow] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const [command, setCommand] = useState<{ line: string; text: string } | null>(null);
  // The page the Page context switch turns on again: the last one this chat had.
  const [page, setPage] = useState<string | null>(props.context);
  const ids = useRef(0);
  const sources = useRef(new Map<string, File>());
  // The files of a paste, a drop or the file chooser, caught before the composer box reduces them to their names.
  const pending = useRef<File[]>([]);
  const root = useRef<HTMLDivElement>(null);
  const line = useRef<string | null>(null);
  const wasLive = useRef(live);
  const upload = props.onUpload;
  const takesFiles = pc && upload !== undefined && !props.off;

  useEffect(() => {
    if (props.context !== null) {
      setPage(props.context);
    }
  }, [props.context]);

  // The line a `/` command ran, beside what it said.
  useEffect(() => {
    if (line.current !== null && props.ran !== null) {
      setCommand({ line: line.current, text: props.ran });
    }
    line.current = null;
  }, [props.ran]);

  // The turn this window sent ended: the next follow-up goes, or they wait (Stop, a failure).
  useEffect(() => {
    if (wasLive.current && !live) {
      const ended = props.turnState === "failed" ? "failed" : props.turnState === "cancelled" ? "cancelled" : "done";
      const next = afterTurn(queue, ended, hold, now);
      setQueue(next.queue);
      setHold(next.hold);
      setNow(null);
      if (next.send) {
        props.onSend({ text: next.send.text, files: next.send.files });
      }
    }
    wasLive.current = live;
  });

  useEffect(() => {
    const box = root.current;
    if (!takesFiles || !box) {
      return undefined;
    }
    const grab = (list: FileList | null | undefined) => {
      pending.current = Array.from(list ?? []);
    };
    const onPaste = (event: ClipboardEvent) => grab(event.clipboardData?.files);
    const onChange = (event: Event) => {
      const input = event.target as HTMLInputElement;
      if (input.type === "file") {
        grab(input.files);
      }
    };
    const onDrop = (event: DragEvent) => grab(event.dataTransfer?.files);
    box.addEventListener("paste", onPaste, true);
    box.addEventListener("change", onChange, true);
    document.addEventListener("drop", onDrop, true);
    return () => {
      box.removeEventListener("paste", onPaste, true);
      box.removeEventListener("change", onChange, true);
      document.removeEventListener("drop", onDrop, true);
    };
  }, [takesFiles]);

  const send = async (id: string, file: File) => {
    if (!upload) {
      return;
    }
    try {
      const base64 = await readBase64(file);
      setFiles((all) => patchFile(all, id, { progress: 0.5 }));
      const first = storedName(file.name);
      for (let attempt = 1; ; attempt += 1) {
        try {
          const added = await upload(attempt === 1 ? first : nextName(first, attempt), base64);
          setFiles((all) => patchFile(all, id, { state: "ready", progress: 1, stored: added.name, bytes: added.bytes }));
          return;
        } catch (error) {
          if (toErrorView(error).code !== "CHAT_FILE_EXISTS" || attempt >= NAME_TRIES) {
            throw error;
          }
        }
      }
    } catch (error) {
      const view = toErrorView(error);
      setFiles((all) => patchFile(all, id, { state: "error", progress: 0, ...refusalOf(view.code, view.message) }));
    }
  };

  const attach = (metas: readonly FileMeta[]) => {
    const caught = pending.current;
    pending.current = [];
    const known = metas.map((meta, at) => {
      const file = caught[at];
      return file && file.name === meta.name && file.size === meta.size ? file : null;
    });
    const result = addFiles(files, draft, metas, () => {
      ids.current += 1;
      return `a${ids.current}`;
    });
    setFiles(result.files);
    onDraft(result.draft);
    result.started.forEach((id, at) => {
      const file = known[at];
      if (id === null) {
        return;
      }
      if (file) {
        sources.current.set(id, file);
        void send(id, file);
      } else {
        setFiles((all) => patchFile(all, id, { state: "error", error: "The file could not be read.", retryable: false }));
      }
    });
  };

  const sendQueued = (entry: QueuedMessage) => {
    setQueue((all) => all.filter((item) => item.id !== entry.id));
    setHold(null);
    props.onSend({ text: entry.text, files: entry.files });
  };

  const submit = () => {
    if (!canSend(draft, files)) {
      return;
    }
    const names = storedNames(files);
    if (live) {
      ids.current += 1;
      setQueue((all) => [...all, { id: `q${ids.current}`, text: draft.trim(), files: names }]);
      onDraft("");
    } else if (names.length > 0) {
      props.onSend({ files: names });
    } else {
      props.onSend();
    }
    setFiles([]);
  };

  const groups = props.disabled ? null : mentionGroups(draft, props.bots, pc ? props.pageContexts : []);
  const count = groups?.reduce((sum, group) => sum + group.items.length, 0) ?? 0;
  const mention: MentionProps | undefined =
    groups && dismissed !== draft
      ? {
          open: true,
          label: "Mention",
          groups,
          empty: "No agent, run or dataset matches",
          active: Math.min(active, Math.max(0, count - 1)),
          onActive: setActive,
          onPick: (id) => {
            setActive(0);
            if (id.startsWith("agent:")) {
              onDraft(insertMention(draft, id.slice("agent:".length)));
            } else {
              onDraft(stripMention(draft));
              props.onContext(id.slice("ref:".length));
            }
          },
          onClose: () => setDismissed(draft),
        }
      : undefined;

  const harness = props.harnesses.find((entry) => entry.name === props.engine.harness);
  const window = modelDetailsOf(harness).find((entry) => (props.engine.model === DEFAULT ? entry.default : entry.id === props.engine.model))?.context_window ?? null;
  const usage = pc ? usageOf(props.usedTokens, window) : null;
  const known = props.harnesses.some((entry) => entry.name === props.engine.harness);
  const harnessOptions = [
    ...props.harnesses.map((entry) => ({ value: entry.name, label: entry.display_name || entry.name, disabled: !entry.ready, detail: entry.ready ? undefined : (entry.reason ?? "Not ready") })),
    ...(known || props.engine.harness === "" ? [] : [{ value: props.engine.harness, label: props.engine.harness }]),
  ];
  const ran = props.ran ? (
    command && command.text === props.ran ? (
      <Stack key="ran" direction="row" gap={2} align="center" wrap>
        <Badge label={command.line} icon="terminal" quiet />
        <Text size="sm" tone="muted" announce>
          {props.ran}
        </Text>
      </Stack>
    ) : (
      <Text key="ran" size="sm" tone="muted" announce>
        {props.ran}
      </Text>
    )
  ) : null;
  const notes = ran ? [...props.notes, ran] : props.notes;
  const tiles =
    files.length > 0 || (pc && props.context) ? (
      <>
        {pc && props.context ? (
          <ContextChip
            address={props.context}
            prefix="Sends the page"
            onOpen={props.onNavigate}
            onRemove={() => {
              setPage(null);
              props.onContext(null);
            }}
          />
        ) : null}
        {files.map((file, at) => (
          <AttachTile
            key={file.id}
            index={at + 1}
            name={file.name}
            size={bytesText(file.bytes)}
            kind={file.kind}
            state={file.state}
            progress={file.progress}
            error={file.error}
            retryable={file.retryable}
            fix={fixOf(file.error)}
            onRemove={() => {
              const next = removeFile(files, draft, file.id);
              sources.current.delete(file.id);
              setFiles(next.files);
              onDraft(next.draft);
            }}
            onRetry={() => {
              const source = sources.current.get(file.id);
              const next = retryFile(files, draft, file.id);
              if (next.started && source) {
                setFiles(next.files);
                onDraft(next.draft);
                void send(file.id, source);
              }
            }}
          />
        ))}
      </>
    ) : null;
  return (
    <div ref={root} style={{ display: "contents" }}>
      <SlashComposer
        value={draft}
        onChange={onDraft}
        onSend={submit}
        running={props.running}
        onStop={props.onStop}
        slash={props.slash}
        onCommand={(name, arg) => {
          line.current = arg === "" ? `/${name}` : `/${name} ${arg}`;
          props.onCommand(name, arg);
        }}
        placeholder={props.placeholder}
        disabled={props.disabled}
        sendDisabled={props.sendDisabled}
        queues={live}
        waiting={files.some((file) => file.state === "uploading")}
        above={
          queue.length > 0 ? (
            <QueueList
              items={queue.map((entry) => ({ id: entry.id, text: entry.text, files: entry.files.length }))}
              onEdit={(id, text) => setQueue((all) => editQueued(all, id, text))}
              onRemove={(id) => {
                const rest = queue.filter((entry) => entry.id !== id);
                setQueue(rest);
                if (rest.length === 0) {
                  setHold(null);
                }
              }}
              onSendNow={(id) => {
                const entry = queue.find((item) => item.id === id);
                if (live) {
                  setNow(id);
                  props.onStop?.();
                } else if (entry) {
                  sendQueued(entry);
                }
              }}
              paused={hold !== null}
              onResume={() => {
                const first = queue[0];
                setHold(null);
                if (!live && first) {
                  sendQueued(first);
                }
              }}
            />
          ) : null
        }
        chips={tiles}
        words={chipsOf(files, props.bots.filter((bot) => bot.enabled).map((bot) => bot.id))}
        mention={mention}
        onFiles={takesFiles ? attach : undefined}
        note={notes.length > 0 ? <Stack gap={1}>{notes}</Stack> : null}
        usage={usage ? <UsageRing value={usage.value} text={usage.text} /> : undefined}
        tools={pc ? <AttachMenu groups={attachMenuGroups(props.pageContexts, props.context, takesFiles)} onPick={props.onContext} onFiles={attach} disabled={props.off} defaultOpen={props.openAttach} /> : null}
        toolsEnd={
          pc ? (
            <>
              {props.engine.harness ? <HarnessBadge harness={props.engine.harness} size={20} /> : null}
              <Select bare look="ghost" label="Harness" value={props.engine.harness} options={harnessOptions} onChange={(value) => props.onEngine(`${value}:${DEFAULT}`)} disabled={props.off || props.running} />
              <ModelChip harness={harness} engine={props.engine} level={props.level} onEngine={props.onEngine} onReasoning={props.onReasoning} disabled={props.off || props.running} />
              {page ? <ContextSwitch on={props.context !== null} page={page} onChange={(on) => props.onContext(on ? page : null)} disabled={props.off} /> : null}
            </>
          ) : null
        }
        footnote={props.footnote}
      />
    </div>
  );
}

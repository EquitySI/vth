import { Bot as BotIcon, Check, Copy, RotateCcw } from "lucide-react";
import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import type { ChatMessage } from "../../api/commands";
import { useI18n } from "../../lib/i18n";
import { parseMarkdownBlocks } from "../../lib/markdown";
import { type ChatTurn, isActive } from "./useChatTurn";

/** Messages longer than this many lines fold until the person opens them. */
export const FOLD_LINES = 40;

function CodeView({ language, code }: { language: string; code: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="my-1.5 overflow-hidden rounded-lg border border-line bg-bg">
      <div className="flex items-center justify-between border-b border-line px-2.5 py-1 text-[10px] text-muted">
        <span className="font-mono">{language || t("chat.code")}</span>
        <button type="button" className="flex items-center gap-1 hover:text-fg" onClick={() => void copy()} aria-label={t("chat.copyCode")}>
          {copied ? <Check size={11} /> : <Copy size={11} />}
          {t(copied ? "common.copied" : "common.copy")}
        </button>
      </div>
      <pre className="overflow-x-auto p-2.5 font-mono text-[11px] leading-relaxed"><code>{code}</code></pre>
    </div>
  );
}

/** The text of an answer: paragraphs and fenced code with Copy; past {@link FOLD_LINES} lines it folds. */
export function MessageBody({ content }: { content: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const lines = content.split(/\r?\n/);
  const folded = !open && lines.length > FOLD_LINES;
  const shown = folded ? lines.slice(0, FOLD_LINES).join("\n") : content;
  return (
    <div>
      {parseMarkdownBlocks(shown).map((b, i) =>
        b.type === "code" ? (
          <CodeView key={i} language={b.language} code={b.code} />
        ) : (
          <p key={i} className="my-1 whitespace-pre-wrap break-words first:mt-0 last:mb-0">{b.text}</p>
        ),
      )}
      {lines.length > FOLD_LINES && (
        <button type="button" className="mt-1 text-[11px] text-accent underline" onClick={() => setOpen(!open)}>
          {open ? t("chat.showLess") : t("chat.showAll", { n: lines.length })}
        </button>
      )}
    </div>
  );
}

function Bubble({ role, children, meta }: { role: "user" | "assistant"; children: ReactNode; meta?: ReactNode }) {
  const mine = role === "user";
  return (
    <div className={`flex flex-col ${mine ? "items-end" : "items-start"}`}>
      {meta && <div className="mb-1 flex items-center gap-1.5 text-[10px] text-muted">{meta}</div>}
      <div
        className={`max-w-[92%] rounded-xl px-3.5 py-2.5 text-xs leading-relaxed md:max-w-[85%] ${
          mine ? "whitespace-pre-wrap break-words rounded-br-none bg-accent text-white" : "rounded-bl-none border border-line bg-hover text-fg"
        }`}
      >
        {children}
      </div>
    </div>
  );
}

const seconds = (from: number, to: number) => Math.max(0, Math.round((to - from) / 1000));

/** "Working for Ns" while the turn runs, then "Worked for Ns"; Not sent shows its reason and Retry. */
function TurnRow({ turn, onRetry }: { turn: ChatTurn; onRetry?: () => void }) {
  const { t } = useI18n();
  const active = isActive(turn);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [active]);
  const n = seconds(turn.startedAt, turn.endedAt ?? now);
  return (
    <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted" data-testid="turn-row" data-phase={turn.phase}>
      <span>
        {turn.phase === "sending"
          ? t("chat.sending")
          : active
            ? t("chat.workingFor", { n })
            : t("chat.workedFor", { n })}
      </span>
      {turn.phase === "stopped" && <span className="text-warn">· {t("chat.stopped")}</span>}
      {turn.phase === "not_sent" && (
        <>
          <span role="status" className="text-bad">· {t("chat.notSent", { reason: turn.reason ?? "" })}</span>
          {onRetry && (
            <button type="button" className="btn btn-sm flex items-center gap-1 text-[11px]" onClick={onRetry}>
              <RotateCcw size={11} /> {t("chat.retry")}
            </button>
          )}
        </>
      )}
    </div>
  );
}

export interface TranscriptProps {
  messages: ChatMessage[];
  turn: ChatTurn | null;
  onRetry?: () => void;
  /** Shown when there is nothing to read yet. */
  empty?: ReactNode;
  loading?: ReactNode;
  /** Shown right after a stored message, such as the evaluation of the turn it answered. */
  after?: (message: ChatMessage) => ReactNode;
}

/** The turns of a session: the stored messages, then the turn in flight. */
export function Transcript({ messages, turn, onRetry, empty, loading, after }: TranscriptProps) {
  const { t } = useI18n();
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [messages, turn]);

  // Once the command stored the turn, the stored messages show it; until then the turn shows itself.
  const last = messages.at(-1);
  const answerStored = turn?.phase === "done" && last?.role === "assistant" && last.content === turn.text;
  const promptStored = turn !== null && last?.role === "user" && last.content === turn.prompt;
  const liveTurn = turn !== null && !answerStored;

  return (
    <div ref={scroll} className="flex-1 space-y-4 overflow-y-auto p-3 md:p-4">
      {loading ??
        (messages.length === 0 && !turn ? (
          empty ?? (
            <div className="flex h-full flex-col items-center justify-center text-center text-muted">
              <BotIcon size={40} className="mb-2 text-line" />
            </div>
          )
        ) : null)}
      {!loading &&
        messages.map((m) => (
          <Fragment key={m.id}>
            <Bubble
              role={m.role}
              meta={
                <>
                  <span className="font-semibold uppercase">{m.role}</span>
                  <span>{new Date(m.created_at).toLocaleTimeString()}</span>
                  {m.usage && typeof m.usage.total_tokens === "number" && <span>{t("chat.tokens", { n: m.usage.total_tokens })}</span>}
                </>
              }
            >
              {m.role === "user" ? m.content : <MessageBody content={m.content} />}
            </Bubble>
            {after?.(m)}
          </Fragment>
        ))}
      {turn && liveTurn && !promptStored && <Bubble role="user">{turn.prompt}</Bubble>}
      {turn?.notice && (
        <div role="alert" className="max-w-[92%] rounded-lg border border-warn bg-warn-bg px-3 py-2 text-xs text-warn md:max-w-[85%]">
          {turn.notice}
        </div>
      )}
      {turn && liveTurn && turn.text && (
        <Bubble role="assistant" meta={isActive(turn) ? <span className="font-semibold uppercase text-accent">{t("botChat.streaming")}</span> : undefined}>
          <MessageBody content={turn.text} />
          {isActive(turn) && <span className="ml-1 inline-block h-3 w-1.5 animate-pulse bg-accent" />}
        </Bubble>
      )}
      {turn && <TurnRow turn={turn} onRetry={onRetry} />}
    </div>
  );
}

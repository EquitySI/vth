import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";
import type { DockContextEvent, DockContextRecord } from "../../api/dock-types";
import { useI18n } from "../../lib/i18n";

/**
 * What was sent with a prompt: "Context sent to <harness>", the page and the summary lines, and the exact block
 * once opened. A stored message gives the whole record; a turn in flight gives only the facts.
 */
export function ContextCard({ context }: { context: DockContextEvent | DockContextRecord }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const block = "text" in context ? context.text : null;
  return (
    <div className="ml-auto max-w-[92%] rounded-lg border border-line bg-panel2 px-2.5 py-1.5 text-[11px] text-muted md:max-w-[85%]" data-testid="context-card">
      <button
        type="button"
        className="flex w-full items-center gap-1 text-left font-medium text-fg"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        {context.sent_to ? t("dock.contextSentTo", { harness: context.sent_to }) : t("dock.contextSent")}
      </button>
      <ul className="mt-1 space-y-0.5 break-words">
        <li>{t("dock.contextPage", { url: context.url })}</li>
        {context.summary.map((line, i) => (
          <li key={i}>{line}</li>
        ))}
      </ul>
      {(context.truncated || context.redacted > 0) && (
        <div className="mt-1 text-warn">
          {context.truncated && t("dock.contextCut")} {context.redacted > 0 && t("dock.contextRedacted", { n: context.redacted })}
        </div>
      )}
      {open &&
        (block !== null ? (
          <pre className="mt-1.5 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded border border-line bg-bg p-2 font-mono text-[10px] text-fg" aria-label={t("dock.contextBlock")}>
            {block}
          </pre>
        ) : (
          <div className="mt-1.5">{t("dock.contextLoading")}</div>
        ))}
      <div className="mt-1 text-[10px]">{t("dock.contextBytes", { n: context.bytes })}</div>
    </div>
  );
}

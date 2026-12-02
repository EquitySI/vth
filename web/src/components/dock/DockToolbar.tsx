import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { chatHarnessesList, chatModels, chatReasoning } from "../../api/commands";
import { errorText } from "../../api/cli";
import { type DockSession } from "../../api/dock-types";
import { sessionHarness } from "../../api/dock";
import { useI18n } from "../../lib/i18n";
import { HarnessPill, ModelPill, ReasoningPill } from "../chat/Composer";

export interface DockToolbarProps {
  /** The session the pills show; the toolbar is empty without one. */
  session: DockSession | null;
  /** The current Home of the bot; "Renew Home" needs it. */
  homeId: string | null;
  busy: boolean;
  onNewSession: () => void;
  onRenew: () => void;
  /** Runs after a harness, model or reasoning change was stored. */
  onChanged: (reset: boolean) => void;
  onError: (message: string) => void;
}

/** Harness, model and reasoning of the open session, "+ New session" and "↻ Renew Home". */
export function DockToolbar({ session, homeId, busy, onNewSession, onRenew, onChanged, onError }: DockToolbarProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const harness = session?.harness ?? null;
  const model = session?.model ?? "";
  const reasoning = session?.reasoning ?? "";
  const [custom, setCustom] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const harnesses = useQuery({ queryKey: ["chat-harnesses"], queryFn: chatHarnessesList, staleTime: 10_000 });
  const modelsQuery = useQuery({
    queryKey: ["chat-models", harness],
    queryFn: () => chatModels(harness as string),
    enabled: Boolean(harness),
    staleTime: 60_000,
  });
  const models = modelsQuery.data?.items ?? [];
  const reasoningQuery = useQuery({
    queryKey: ["chat-reasoning", harness, model],
    queryFn: () => chatReasoning(harness as string, model || undefined),
    enabled: Boolean(harness),
    staleTime: 60_000,
  });
  const listed = models.find((m) => m.id === model)?.reasoning_levels ?? [];
  const levels = listed.length > 0 ? listed : (reasoningQuery.data?.items ?? []);

  const change = async (next: { harness: string; model?: string; reasoning?: string }) => {
    if (!session || saving) return;
    setSaving(true);
    try {
      const result = await sessionHarness(session.id, next);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["chat-session", session.id] }),
        qc.invalidateQueries({ queryKey: ["chat-sessions"] }),
        qc.invalidateQueries({ queryKey: ["chat-home"] }),
      ]);
      onChanged(result.conversation_reset);
    } catch (e) {
      onError(errorText(e));
    } finally {
      setSaving(false);
    }
  };

  // A typed model id is stored a moment after the last key, not on every key.
  useEffect(() => {
    if (custom === null || !custom.trim() || custom.trim() === model || !harness) return;
    const timer = setTimeout(() => void change({ harness, model: custom.trim() }), 700);
    return () => clearTimeout(timer);
  }, [custom]); // eslint-disable-line react-hooks/exhaustive-deps

  const locked = busy || saving || !session;
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2 text-xs" data-testid="dock-toolbar">
      <fieldset disabled={locked} className="m-0 flex min-w-0 flex-wrap items-center gap-2 border-0 p-0">
        <HarnessPill
          items={harnesses.data ?? []}
          value={harness}
          onChange={(name) => {
            if (name !== harness) void change({ harness: name });
          }}
        />
        <ModelPill
          models={models}
          value={model}
          onChange={(id) => harness && id !== model && void change({ harness, model: id })}
          custom={custom}
          onCustom={setCustom}
          source={modelsQuery.data?.source}
          note={modelsQuery.data?.note}
        />
        <ReasoningPill
          levels={levels}
          value={reasoning}
          onChange={(level) => harness && level !== reasoning && level !== "" && void change({ harness, reasoning: level })}
        />
      </fieldset>
      <span className="ml-auto flex items-center gap-1.5">
        <button type="button" className="btn btn-sm flex items-center gap-1" disabled={busy} onClick={onNewSession}>
          <Plus size={12} /> {t("dock.newSession")}
        </button>
        {homeId && (
          <button type="button" className="btn btn-sm flex items-center gap-1" disabled={busy} onClick={onRenew} title={t("dock.renewTitle")}>
            <RotateCcw size={12} /> {t("dock.renewHome")}
          </button>
        )}
      </span>
    </div>
  );
}

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { agentReset, agentSet, agentShow } from "../../../api/bots";
import type { BotInfo } from "../../../api/bots-types";
import { ApiError, errorText } from "../../../api/cli";
import { soulReset, soulSet, soulShow } from "../../../api/dock";
import { useI18n } from "../../../lib/i18n";
import { ProfileFileEditor } from "../../dock/ProfileFileEditor";
import { Loading, Modal } from "../../ui";
import type { BotTabProps } from "./index";

export function InstructionsTab({ bot }: BotTabProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: ["bots", bot.id, "agent"],
    queryFn: () => agentShow(bot.id),
  });

  const [text, setText] = useState("");
  const [sha256, setSha256] = useState("");
  const [originalText, setOriginalText] = useState("");
  const [conflict, setConflict] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);
  const [savedSuccess, setSavedSuccess] = useState(false);

  useEffect(() => {
    if (query.data) {
      setText(query.data.text);
      setOriginalText(query.data.text);
      setSha256(query.data.sha256);
      setConflict(false);
      setSaveError(null);
    }
  }, [query.data]);

  if (query.isLoading) {
    return <Loading label={t("instructions.loading")} />;
  }

  if (query.isError) {
    return (
      <div className="card p-6 border-line bg-panel flex flex-col items-center justify-center gap-3 text-center">
        <p className="text-bad text-sm font-medium whitespace-pre-wrap">
          {errorText(query.error)}
        </p>
        <button
          type="button"
          className="btn"
          onClick={() => void query.refetch()}
        >
          {t("bots.retry")}
        </button>
      </div>
    );
  }

  const resetAbout = t("instructions.resetAbout").split("{file}");
  const byteCount = new TextEncoder().encode(text).length;
  const isOverLimit = byteCount > 65536;
  const isDirty = text !== originalText;

  const handleSave = async (forceOverwrite = false) => {
    setSaving(true);
    setSaveError(null);
    setSavedSuccess(false);
    try {
      const ifMatch = forceOverwrite ? undefined : sha256;
      const res = await agentSet(bot.id, text, ifMatch);
      setSha256(res.sha256);
      setOriginalText(text);
      setConflict(false);
      setSavedSuccess(true);
      setTimeout(() => setSavedSuccess(false), 2000);
      qc.invalidateQueries({ queryKey: ["bots", bot.id, "agent"] });
    } catch (err: unknown) {
      if (
        (err instanceof ApiError && err.kind === "BOT_CONFLICT") ||
        (err as { kind?: string })?.kind === "BOT_CONFLICT"
      ) {
        setConflict(true);
      } else {
        setSaveError(errorText(err));
      }
    } finally {
      setSaving(false);
    }
  };

  const handleReload = async () => {
    setConflict(false);
    setSaveError(null);
    const res = await query.refetch();
    if (res.data) {
      setText(res.data.text);
      setOriginalText(res.data.text);
      setSha256(res.data.sha256);
    }
  };

  const handleRevert = () => {
    setText(originalText);
    setConflict(false);
    setSaveError(null);
  };

  const handleReset = async () => {
    setSaving(true);
    setSaveError(null);
    try {
      const res = await agentReset(bot.id);
      setSha256(res.sha256);
      const updated = await query.refetch();
      if (updated.data) {
        setText(updated.data.text);
        setOriginalText(updated.data.text);
        setSha256(updated.data.sha256);
      }
      setConflict(false);
      setConfirmReset(false);
    } catch (err: unknown) {
      setSaveError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="flex flex-col gap-4 min-h-[500px]">
      {conflict && (
        <div
          role="alert"
          className="p-3.5 rounded-xl border border-warn bg-warn-bg text-warn flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-sm"
        >
          <div className="flex items-center gap-2">
            <AlertTriangle size={16} className="shrink-0" />
            <span>
              {t("editor.conflict", { file: "AGENT.md" })}
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              className="btn btn-sm"
              onClick={handleReload}
              disabled={saving}
            >
              {t("editor.reload")}
            </button>
            <button
              type="button"
              className="btn btn-sm bg-warn text-white border-warn hover:bg-warn/90"
              onClick={() => void handleSave(true)}
              disabled={saving}
            >
              {t("editor.overwrite")}
            </button>
          </div>
        </div>
      )}

      {saveError && (
        <div className="text-bad text-xs bg-bad-bg p-3 rounded-lg border border-bad">
          {saveError}
        </div>
      )}

      <div className="flex flex-col flex-1">
        <textarea
          aria-label={t("instructions.editorLabel")}
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="w-full flex-1 min-h-[420px] font-mono text-xs sm:text-sm bg-panel border border-line rounded-xl p-4 resize-y outline-none focus:border-accent"
          placeholder={t("instructions.placeholder")}
          spellCheck={false}
        />
      </div>

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-1 border-t border-line">
        <div className="flex items-center gap-2 text-xs">
          <span
            className={`font-mono ${isOverLimit ? "text-bad font-semibold" : "text-muted"}`}
          >
            {t("instructions.bytes", { n: byteCount })}
          </span>
          {isOverLimit && (
            <span className="text-bad text-xs">
              {t("instructions.overLimit")}
            </span>
          )}
          {savedSuccess && (
            <span className="text-good flex items-center gap-1 font-medium">
              <Check size={13} /> {t("editor.saved")}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            className="btn text-bad hover:border-bad"
            onClick={() => setConfirmReset(true)}
            disabled={saving}
          >
            <RotateCcw size={13} /> {t("editor.resetDefault")}
          </button>
          <button
            type="button"
            className="btn"
            onClick={handleRevert}
            disabled={!isDirty || saving}
          >
            {t("editor.revert")}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void handleSave(false)}
            disabled={saving || !isDirty || isOverLimit}
          >
            {t(saving ? "bots.saving" : "bots.save")}
          </button>
        </div>
      </div>

      {confirmReset && (
        <Modal
          title={t("editor.resetDefault")}
          onClose={() => setConfirmReset(false)}
          width={420}
          footer={
            <div className="flex justify-end gap-2">
              <button
                type="button"
                className="btn"
                onClick={() => setConfirmReset(false)}
                disabled={saving}
              >
                {t("bots.cancel")}
              </button>
              <button
                type="button"
                className="btn bg-bad text-white border-bad hover:bg-bad/90"
                onClick={() => void handleReset()}
                disabled={saving}
              >
                {t(saving ? "editor.resetting" : "editor.resetDefault")}
              </button>
            </div>
          }
        >
          <p className="text-sm text-fg">
            {resetAbout[0]}<code className="code">AGENT.md</code>{resetAbout[1]}
          </p>
        </Modal>
      )}
      <SoulSection bot={bot} />
    </div>
  );
}

/** SOUL.md of the bot: who it is and how it works, beside its AGENTS.md instructions. */
function SoulSection({ bot }: { bot: BotInfo }) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const query = useQuery({ queryKey: ["bots", bot.id, "soul"], queryFn: () => soulShow(bot.id) });
  const [text, setText] = useState("");
  const [sha, setSha] = useState("");
  const [original, setOriginal] = useState("");
  const [conflict, setConflict] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!query.data) return;
    setText(query.data.text);
    setOriginal(query.data.text);
    setSha(query.data.sha256);
    setConflict(false);
  }, [query.data]);

  if (query.isLoading) return null;
  if (query.isError) return null;

  const save = async (overwrite = false) => {
    setBusy(true);
    setError(null);
    try {
      const res = await soulSet(bot.id, text, overwrite ? undefined : sha);
      setSha(res.sha256);
      setOriginal(text);
      setConflict(false);
      void qc.invalidateQueries({ queryKey: ["bots", bot.id, "soul"] });
    } catch (e) {
      if (e instanceof ApiError && e.kind === "BOT_CONFLICT") setConflict(true);
      else setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const reset = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await soulReset(bot.id);
      setText(res.text);
      setOriginal(res.text);
      setSha(res.sha256);
      setConflict(false);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="flex flex-col gap-2 border-t border-line pt-4" data-testid="soul-section">
      <h3 className="text-sm font-semibold">SOUL.md</h3>
      {error && <div role="alert" className="rounded-lg border border-bad bg-bad-bg p-2 text-xs text-bad">{error}</div>}
      <ProfileFileEditor
        file="SOUL.md"
        value={text}
        onChange={setText}
        isDefault={query.data?.default && text === original}
        conflict={conflict}
        onReload={() => void query.refetch()}
        onOverwrite={() => void save(true)}
        onResetDefault={() => void reset()}
        disabled={busy}
      />
      <div className="flex justify-end">
        <button type="button" className="btn btn-primary" onClick={() => void save()} disabled={busy || text === original}>
          {busy ? t("bots.saving") : t("cfg.saveSoul")}
        </button>
      </div>
    </section>
  );
}

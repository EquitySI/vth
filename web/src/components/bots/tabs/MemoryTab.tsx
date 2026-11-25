import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Plus, Trash2 } from "lucide-react";
import React, { useEffect, useState } from "react";
import {
  memoryAppend,
  memoryDelete,
  memoryList,
  memorySet,
  memoryShow,
} from "../../../api/bots";
import type { MemoryListItem } from "../../../api/bots-types";
import { ApiError, errorText } from "../../../api/cli";
import { useI18n } from "../../../lib/i18n";
import { Loading, Modal } from "../../ui";
import type { BotTabProps } from "./index";

function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

export function MemoryTab({ bot }: BotTabProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const listQuery = useQuery({
    queryKey: ["bots", bot.id, "memory"],
    queryFn: () => memoryList(bot.id),
  });

  const memoryData = listQuery.data;
  const rawItems = memoryData?.items ?? [];

  // MEMORY.md must be first
  const memoryFiles: MemoryListItem[] = [...rawItems].sort((a, b) => {
    if (a.file === "MEMORY.md") return -1;
    if (b.file === "MEMORY.md") return 1;
    return a.file.localeCompare(b.file);
  });

  const [selectedFile, setSelectedFile] = useState<string>("MEMORY.md");
  const [noteText, setNoteText] = useState("");
  const [addingNote, setAddingNote] = useState(false);
  const [noteError, setNoteError] = useState<string | null>(null);

  // Editor states
  const [text, setText] = useState("");
  const [sha256, setSha256] = useState("");
  const [originalText, setOriginalText] = useState("");
  const [conflict, setConflict] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const detailQuery = useQuery({
    queryKey: ["bots", bot.id, "memory", selectedFile],
    queryFn: () => memoryShow(bot.id, selectedFile),
    enabled: Boolean(selectedFile),
  });

  useEffect(() => {
    if (detailQuery.data) {
      setText(detailQuery.data.text);
      setOriginalText(detailQuery.data.text);
      setSha256(detailQuery.data.sha256);
      setConflict(false);
      setSaveError(null);
    }
  }, [detailQuery.data]);

  if (listQuery.isLoading) {
    return <Loading label={t("memory.loading")} />;
  }

  if (listQuery.isError) {
    return (
      <div className="card p-6 border-line bg-panel flex flex-col items-center justify-center gap-3 text-center">
        <p className="text-bad text-sm font-medium whitespace-pre-wrap">
          {errorText(listQuery.error)}
        </p>
        <button
          type="button"
          className="btn"
          onClick={() => void listQuery.refetch()}
        >
          {t("bots.retry")}
        </button>
      </div>
    );
  }

  const confirmDeleteText = t("memory.deleteAbout").split("{file}");
  const totalBytes = memoryData?.total_bytes ?? 0;
  const limitBytes = memoryData?.limit_bytes ?? 1048576;
  const overLimit = memoryData?.over_limit ?? totalBytes > limitBytes;
  const usagePct = Math.min(100, Math.round((totalBytes / limitBytes) * 100));
  const isDirty = text !== originalText;

  const handleAddNote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!noteText.trim()) return;
    setAddingNote(true);
    setNoteError(null);
    try {
      await memoryAppend(bot.id, noteText.trim());
      setNoteText("");
      await listQuery.refetch();
      if (selectedFile === "MEMORY.md") {
        await detailQuery.refetch();
      }
    } catch (err: unknown) {
      setNoteError(errorText(err));
    } finally {
      setAddingNote(false);
    }
  };

  const handleSave = async (forceOverwrite = false) => {
    setSaving(true);
    setSaveError(null);
    try {
      const ifMatch = forceOverwrite ? undefined : sha256;
      const res = await memorySet(bot.id, selectedFile, text, ifMatch);
      setSha256(res.sha256);
      setOriginalText(text);
      setConflict(false);
      qc.invalidateQueries({ queryKey: ["bots", bot.id, "memory"] });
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
    const res = await detailQuery.refetch();
    if (res.data) {
      setText(res.data.text);
      setOriginalText(res.data.text);
      setSha256(res.data.sha256);
    }
  };

  const handleDelete = async () => {
    if (selectedFile === "MEMORY.md") return;
    setDeleting(true);
    try {
      await memoryDelete(bot.id, selectedFile);
      setConfirmDelete(false);
      setSelectedFile("MEMORY.md");
      await listQuery.refetch();
    } catch (err: unknown) {
      setSaveError(errorText(err));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="grid grid-cols-1 md:grid-cols-12 gap-5 min-h-[500px]">
      {/* Left pane: note input, bar, files */}
      <div className="md:col-span-4 flex flex-col gap-4">
        {/* Add a note input */}
        <form onSubmit={handleAddNote} className="flex flex-col gap-1.5">
          <label className="text-xs font-semibold text-fg">{t("memory.addNote")}</label>
          <div className="flex gap-2">
            <input
              type="text"
              placeholder={t("memory.addNotePlaceholder")}
              className="input text-xs flex-1"
              value={noteText}
              onChange={(e) => setNoteText(e.target.value)}
              disabled={addingNote}
            />
            <button
              type="submit"
              className="btn btn-sm btn-primary"
              disabled={addingNote || !noteText.trim()}
            >
              <Plus size={13} /> {t("memory.add")}
            </button>
          </div>
          {noteError && (
            <p className="text-bad text-[11px] mt-0.5">{noteError}</p>
          )}
        </form>

        {/* Memory used bar */}
        <div className="flex flex-col gap-1 text-xs card p-3 border-line bg-panel">
          <div className="flex justify-between items-center text-muted">
            <span className="font-mono">{t("memory.used", { used: formatBytes(totalBytes) })}</span>
            {overLimit ? (
              <span className="text-bad font-semibold">{t("memory.overLimit")}</span>
            ) : (
              <span>{usagePct}%</span>
            )}
          </div>
          <div className="w-full bg-panel2 h-2 rounded-full overflow-hidden border border-line">
            <div
              className={`h-full rounded-full transition-all ${
                overLimit ? "bg-bad" : "bg-accent"
              }`}
              style={{ width: `${usagePct}%` }}
            />
          </div>
        </div>

        {/* File list */}
        <div className="flex flex-col gap-1.5 overflow-y-auto max-h-[500px] pr-1">
          <span className="text-xs font-semibold text-muted px-1">{t("memory.files")}</span>
          {memoryFiles.map((f: MemoryListItem) => {
            const isSelected = f.file === selectedFile;
            return (
              <button
                key={f.file}
                type="button"
                onClick={() => setSelectedFile(f.file)}
                className={`text-left px-3 py-2.5 rounded-xl border transition-all flex items-center justify-between gap-2 ${
                  isSelected
                    ? "border-accent bg-accent-bg"
                    : "border-line bg-panel hover:bg-hover"
                }`}
              >
                <span className="font-mono text-xs font-medium text-fg truncate">
                  {f.file}
                </span>
                <span className="font-mono text-[11px] text-muted shrink-0">
                  {formatBytes(f.bytes)}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Right pane: editor */}
      <div className="md:col-span-8 flex flex-col gap-4">
        {selectedFile && (
          detailQuery.isLoading ? (
            <Loading label={t("memory.loadingFile")} />
          ) : detailQuery.isError ? (
            <div className="card p-6 border-line bg-panel flex flex-col items-center justify-center gap-3 text-center">
              <p className="text-bad text-sm font-medium whitespace-pre-wrap">
                {errorText(detailQuery.error)}
              </p>
              <button
                type="button"
                className="btn"
                onClick={() => void detailQuery.refetch()}
              >
                {t("bots.retry")}
              </button>
            </div>
          ) : (
            <div className="flex flex-col gap-3 flex-1">
              {conflict && (
                <div
                  role="alert"
                  className="p-3.5 rounded-xl border border-warn bg-warn-bg text-warn flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-sm"
                >
                  <div className="flex items-center gap-2">
                    <AlertTriangle size={16} className="shrink-0" />
                    <span>
                      {t("editor.conflict", { file: selectedFile })}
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

              <div className="flex items-center justify-between gap-2 border-b border-line pb-2">
                <h3 className="font-mono text-sm font-bold text-fg">
                  memory/{selectedFile}
                </h3>
                <div className="flex items-center gap-2">
                  {selectedFile !== "MEMORY.md" && (
                    <button
                      type="button"
                      className="btn btn-sm text-bad hover:border-bad"
                      onClick={() => setConfirmDelete(true)}
                      disabled={saving}
                    >
                      <Trash2 size={13} /> {t("bots.delete")}
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    onClick={() => void handleSave(false)}
                    disabled={saving || !isDirty}
                  >
                    {t(saving ? "bots.saving" : "bots.save")}
                  </button>
                </div>
              </div>

              <textarea
                aria-label={t("memory.editorLabel", { file: selectedFile })}
                value={text}
                onChange={(e) => setText(e.target.value)}
                className="w-full flex-1 min-h-[420px] font-mono text-xs sm:text-sm bg-panel border border-line rounded-xl p-4 resize-y outline-none focus:border-accent"
                placeholder={t("memory.placeholder")}
                spellCheck={false}
              />
            </div>
          )
        )}
      </div>

      {/* Delete confirm dialog */}
      {confirmDelete && (
        <Modal
          title={t("memory.deleteTitle", { file: selectedFile })}
          onClose={() => setConfirmDelete(false)}
          width={400}
          footer={
            <div className="flex justify-end gap-2">
              <button
                type="button"
                className="btn"
                onClick={() => setConfirmDelete(false)}
                disabled={deleting}
              >
                {t("bots.cancel")}
              </button>
              <button
                type="button"
                className="btn bg-bad text-white border-bad hover:bg-bad/90"
                onClick={() => void handleDelete()}
                disabled={deleting}
              >
                {t(deleting ? "bots.deleting" : "memory.deleteFile")}
              </button>
            </div>
          }
        >
          <p className="text-sm text-fg">
            {confirmDeleteText[0]}<code className="code">{selectedFile}</code>{confirmDeleteText[1]}
          </p>
        </Modal>
      )}
    </div>
  );
}

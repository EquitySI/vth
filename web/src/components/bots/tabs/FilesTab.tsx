import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Download,
  FileText,
  Folder,
  Link as LinkIcon,
  Trash2,
  Upload,
} from "lucide-react";
import React, { useRef, useState } from "react";
import {
  fileDelete,
  fileRead,
  filesList,
  fileWrite,
} from "../../../api/bots";
import type { FileListItem, FileReadResponse } from "../../../api/bots-types";
import { ApiError, errorText } from "../../../api/cli";
import { useI18n } from "../../../lib/i18n";
import { Badge, Empty, Loading, Modal } from "../../ui";
import type { BotTabProps } from "./index";

function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

export function FilesTab({ bot }: BotTabProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [currentPath, setCurrentPath] = useState<string>("");
  const [viewingFile, setViewingFile] = useState<FileListItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<FileListItem | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [tabError, setTabError] = useState<string | null>(null);

  const listQuery = useQuery({
    queryKey: ["bots", bot.id, "files", currentPath],
    queryFn: () => filesList(bot.id, currentPath || undefined),
  });

  const files = listQuery.data?.items ?? [];

  // File viewer query
  const viewQuery = useQuery({
    queryKey: ["bots", bot.id, "files", "view", viewingFile?.path],
    queryFn: () => fileRead(bot.id, viewingFile!.path, false),
    enabled: Boolean(viewingFile && viewingFile.type === "file"),
  });

  const [editorText, setEditorText] = useState("");
  const [editorSha, setEditorSha] = useState("");
  const [savingFile, setSavingFile] = useState(false);
  const [fileConflict, setFileConflict] = useState(false);
  const [viewerError, setViewerError] = useState<string | null>(null);

  React.useEffect(() => {
    if (viewQuery.data) {
      setEditorText(viewQuery.data.content ?? "");
      setEditorSha(viewQuery.data.sha256);
      setFileConflict(false);
      setViewerError(null);
    }
  }, [viewQuery.data]);

  if (listQuery.isLoading) {
    return <Loading label={t("files.loading")} />;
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

  const breadcrumbSegments = currentPath ? currentPath.split("/").filter(Boolean) : [];

  const navigateToBreadcrumb = (index: number) => {
    if (index < 0) {
      setCurrentPath("");
    } else {
      setCurrentPath(breadcrumbSegments.slice(0, index + 1).join("/"));
    }
  };

  const handleUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setUploading(true);
    setTabError(null);

    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const dataUrl = reader.result as string;
        const base64Index = dataUrl.indexOf(";base64,");
        const base64 = base64Index >= 0 ? dataUrl.slice(base64Index + 8) : "";
        const targetPath = currentPath ? `${currentPath}/${file.name}` : file.name;
        await fileWrite(bot.id, targetPath, base64, { base64: true });
        await listQuery.refetch();
      } catch (err: unknown) {
        setTabError(errorText(err));
      } finally {
        setUploading(false);
        if (fileInputRef.current) fileInputRef.current.value = "";
      }
    };
    reader.onerror = () => {
      setTabError(t("files.readFailed"));
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    };
    reader.readAsDataURL(file);
  };

  const handleDownload = async (item: FileListItem, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      const res: FileReadResponse = await fileRead(bot.id, item.path, true);
      const byteCharacters = atob(res.content);
      const byteNumbers = new Array(byteCharacters.length);
      for (let i = 0; i < byteCharacters.length; i++) {
        byteNumbers[i] = byteCharacters.charCodeAt(i);
      }
      const byteArray = new Uint8Array(byteNumbers);
      const blob = new Blob([byteArray], { type: "application/octet-stream" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = item.name;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setTabError(errorText(err));
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      const isDir = deleteTarget.type === "dir";
      await fileDelete(bot.id, deleteTarget.path, isDir);
      setDeleteTarget(null);
      await listQuery.refetch();
    } catch (err: unknown) {
      setTabError(errorText(err));
    } finally {
      setDeleting(false);
    }
  };

  const handleSaveFile = async (forceOverwrite = false) => {
    if (!viewingFile) return;
    setSavingFile(true);
    setViewerError(null);
    try {
      const ifMatch = forceOverwrite ? undefined : editorSha;
      const res = await fileWrite(bot.id, viewingFile.path, editorText, { ifMatch });
      setEditorSha(res.sha256);
      setFileConflict(false);
      qc.invalidateQueries({ queryKey: ["bots", bot.id, "files"] });
      setViewingFile(null);
    } catch (err: unknown) {
      if (
        (err instanceof ApiError && err.kind === "BOT_CONFLICT") ||
        (err as { kind?: string })?.kind === "BOT_CONFLICT"
      ) {
        setFileConflict(true);
      } else {
        setViewerError(errorText(err));
      }
    } finally {
      setSavingFile(false);
    }
  };

  return (
    <div className="flex flex-col gap-4 min-h-[500px]">
      {/* Top toolbar: Breadcrumbs and Upload button */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-line">
        <nav aria-label={t("files.breadcrumbs")} className="flex items-center gap-1.5 text-xs text-muted flex-wrap">
          <button
            type="button"
            className={`hover:text-fg font-mono ${!currentPath ? "text-fg font-semibold" : ""}`}
            onClick={() => navigateToBreadcrumb(-1)}
          >
            files/
          </button>
          {breadcrumbSegments.map((seg, i) => {
            const isLast = i === breadcrumbSegments.length - 1;
            return (
              <React.Fragment key={seg}>
                <span>/</span>
                <button
                  type="button"
                  className={`hover:text-fg font-mono ${isLast ? "text-fg font-semibold" : ""}`}
                  onClick={() => navigateToBreadcrumb(i)}
                >
                  {seg}
                </button>
              </React.Fragment>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          <input
            type="file"
            ref={fileInputRef}
            className="hidden"
            onChange={handleUpload}
          />
          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
          >
            <Upload size={13} /> {t(uploading ? "files.uploading" : "files.upload")}
          </button>
        </div>
      </div>

      {tabError && (
        <div className="text-bad text-xs bg-bad-bg p-3 rounded-lg border border-bad">
          {tabError}
        </div>
      )}

      {/* Files Table */}
      {files.length === 0 ? (
        <Empty>{t("files.empty")}</Empty>
      ) : (
        <div className="overflow-x-auto card border-line bg-panel">
          <table className="grid">
            <thead>
              <tr>
                <th className="w-1/2">{t("bots.name")}</th>
                <th className="w-1/6 r">{t("files.colSize")}</th>
                <th className="w-1/4">{t("files.colUpdated")}</th>
                <th className="w-1/12 c">{t("bots.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {files.map((item: FileListItem) => {
                const isDir = item.type === "dir";
                const isLink = item.type === "symlink" || (item.type as string) === "link";
                const isFile = item.type === "file";

                return (
                  <tr
                    key={item.path}
                    className={isDir || isFile ? "cursor-pointer" : ""}
                    onClick={() => {
                      if (isDir) {
                        setCurrentPath(item.path);
                      } else if (isFile) {
                        setViewingFile(item);
                      }
                    }}
                  >
                    <td>
                      <div className="flex items-center gap-2 font-mono text-xs">
                        {isDir ? (
                          <Folder size={14} className="text-accent shrink-0" />
                        ) : isLink ? (
                          <LinkIcon size={14} className="text-warn shrink-0" />
                        ) : (
                          <FileText size={14} className="text-muted shrink-0" />
                        )}
                        <span className="truncate">{item.name}</span>
                        {isLink && <Badge kind="warn">{t("files.link")}</Badge>}
                      </div>
                    </td>
                    <td className="r font-mono text-xs text-muted">
                      {isDir ? "-" : formatBytes(item.bytes)}
                    </td>
                    <td className="font-mono text-xs text-muted">
                      {item.updated_at ? item.updated_at.slice(0, 19).replace("T", " ") : "-"}
                    </td>
                    <td className="c">
                      <div className="flex items-center justify-center gap-1">
                        {isFile && (
                          <button
                            type="button"
                            className="iconbtn"
                            aria-label={t("files.downloadName", { name: item.name })}
                            onClick={(e) => void handleDownload(item, e)}
                          >
                            <Download size={13} />
                          </button>
                        )}
                        <button
                          type="button"
                          className="iconbtn text-bad hover:bg-bad-bg"
                          aria-label={t("files.deleteName", { name: item.name })}
                          onClick={(e) => {
                            e.stopPropagation();
                            setDeleteTarget(item);
                          }}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Delete confirmation dialog */}
      {deleteTarget && (
        <Modal
          title={deleteTarget.type === "dir" ? t("files.deleteFolder") : t("files.deleteName", { name: deleteTarget.name })}
          onClose={() => setDeleteTarget(null)}
          width={400}
          footer={
            <div className="flex justify-end gap-2">
              <button
                type="button"
                className="btn"
                onClick={() => setDeleteTarget(null)}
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
                {t(deleting ? "bots.deleting" : "bots.delete")}
              </button>
            </div>
          }
        >
          <p className="text-sm text-fg">
            {deleteTarget.type === "dir"
              ? t("files.deleteFolderAbout")
              : t("files.deleteFileAbout", { name: deleteTarget.name })}
          </p>
        </Modal>
      )}

      {/* File viewer/editor modal */}
      {viewingFile && (
        <Modal
          title={`files/${viewingFile.path}`}
          onClose={() => setViewingFile(null)}
          width={700}
          footer={
            <div className="flex justify-between items-center w-full">
              <span className="text-xs text-muted font-mono">
                {formatBytes(viewingFile.bytes)}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  className="btn"
                  onClick={() => setViewingFile(null)}
                  disabled={savingFile}
                >
                  {t("files.close")}
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => void handleSaveFile(false)}
                  disabled={savingFile}
                >
                  {t(savingFile ? "bots.saving" : "bots.save")}
                </button>
              </div>
            </div>
          }
        >
          {viewQuery.isLoading ? (
            <Loading label={t("files.loadingContents")} />
          ) : viewQuery.isError ? (
            <div className="text-bad text-xs bg-bad-bg p-3 rounded-lg border border-bad">
              {errorText(viewQuery.error)}
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              {fileConflict && (
                <div
                  role="alert"
                  className="p-3 rounded-lg border border-warn bg-warn-bg text-warn flex items-center justify-between gap-3 text-xs"
                >
                  <span>
                    {t("files.conflict")}
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm bg-warn text-white border-warn hover:bg-warn/90"
                    onClick={() => void handleSaveFile(true)}
                    disabled={savingFile}
                  >
                    {t("editor.overwrite")}
                  </button>
                </div>
              )}

              {viewerError && (
                <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg border border-bad">
                  {viewerError}
                </div>
              )}

              <textarea
                aria-label={t("files.editorFor", { name: viewingFile.name })}
                value={editorText}
                onChange={(e) => setEditorText(e.target.value)}
                className="w-full h-80 font-mono text-xs sm:text-sm bg-panel border border-line rounded-xl p-3 resize-y outline-none focus:border-accent"
                spellCheck={false}
              />
            </div>
          )}
        </Modal>
      )}
    </div>
  );
}

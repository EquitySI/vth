import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { validateBotId } from "../../api/bots";
import { ApiError, errorText } from "../../api/cli";
import { sharedSkillDelete, sharedSkillSet, sharedSkillShow, sharedSkillsList } from "../../api/dock";
import { useI18n } from "../../lib/i18n";
import { idError } from "../bots/idError";
import { Empty, Loading, Modal } from "../ui";
import { newSkillText } from "./SkillsPanel";

export interface SharedSkillsDialogProps {
  onClose: () => void;
}

const isConflict = (e: unknown) => e instanceof ApiError && e.kind === "BOT_CONFLICT";

/** The skills every bot reads (spec 39 section 7): list, add, edit and delete. Only the person writes them. */
export function SharedSkillsDialog({ onClose }: SharedSkillsDialogProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["bots-shared-skills"], queryFn: sharedSkillsList });
  const [selected, setSelected] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [sha, setSha] = useState<string | undefined>(undefined);
  const [original, setOriginal] = useState("");
  const [isNew, setIsNew] = useState(false);
  const [newName, setNewName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [busy, setBusy] = useState(false);

  const detail = useQuery({
    queryKey: ["bots-shared-skills", selected],
    queryFn: () => sharedSkillShow(selected as string),
    enabled: Boolean(selected) && !isNew,
  });
  useEffect(() => {
    if (!detail.data) return;
    setText(detail.data.text);
    setOriginal(detail.data.text);
    setSha(detail.data.sha256);
    setConflict(false);
  }, [detail.data]);

  const refresh = () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ["bots-shared-skills"] }),
      // every bot's skill list changes with a shared skill
      qc.invalidateQueries({ queryKey: ["bot-profile"] }),
      qc.invalidateQueries({ queryKey: ["bots"] }),
    ]);

  const add = () => {
    const problem = validateBotId(newName);
    if (problem) return setError(idError(t, problem));
    setSelected(newName);
    setIsNew(true);
    setText(newSkillText(newName));
    setOriginal("");
    setSha(undefined);
    setNewName("");
    setError(null);
  };

  const save = async (overwrite = false) => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const res = await sharedSkillSet(selected, text, overwrite || isNew ? undefined : sha);
      setSha(res.sha256);
      setOriginal(text);
      setIsNew(false);
      setConflict(false);
      await refresh();
    } catch (e) {
      if (isConflict(e)) setConflict(true);
      else setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!selected || isNew) return;
    if (!window.confirm(t("sskill.confirmDelete", { name: selected }))) return;
    setBusy(true);
    setError(null);
    try {
      await sharedSkillDelete(selected);
      setSelected(null);
      setText("");
      await refresh();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const items = list.data ?? [];
  return (
    <Modal title={t("sskill.title")} onClose={onClose} width={860}>
      <div className="flex flex-col gap-3" data-testid="shared-skills-dialog">
        <p className="text-xs text-muted">{t("sskill.hint")}</p>
        {error && <div role="alert" className="rounded-lg border border-bad bg-bad-bg p-2 text-xs text-bad">{error}</div>}
        {conflict && (
          <div role="alert" className="flex items-center justify-between gap-2 rounded-xl border border-warn bg-warn-bg p-3 text-sm text-warn">
            <span>{t("cfg.conflict", { file: "SKILL.md" })}</span>
            <span className="flex gap-2">
              <button type="button" className="btn btn-sm" onClick={() => void detail.refetch()} disabled={busy}>{t("cfg.reload")}</button>
              <button type="button" className="btn btn-sm" onClick={() => void save(true)} disabled={busy}>{t("cfg.overwrite")}</button>
            </span>
          </div>
        )}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-12">
          <div className="flex flex-col gap-2 md:col-span-4">
            <div className="flex gap-2">
              <input
                className="input min-w-0 flex-1 font-mono"
                aria-label={t("cfg.skillName")}
                placeholder="house-style"
                value={newName}
                onChange={(e) => setNewName(e.target.value.toLowerCase())}
              />
              <button type="button" className="btn btn-sm" onClick={add} disabled={!newName}>
                <Plus size={13} /> {t("cfg.skillAdd")}
              </button>
            </div>
            {list.isLoading ? (
              <Loading />
            ) : items.length === 0 && !isNew ? (
              <Empty>{t("sskill.empty")}</Empty>
            ) : (
              <ul className="flex max-h-[320px] flex-col gap-1 overflow-y-auto">
                {items.map((s) => (
                  <li key={s.name}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelected(s.name);
                        setIsNew(false);
                      }}
                      aria-current={selected === s.name ? "true" : undefined}
                      className={`w-full rounded-xl border p-2 text-left ${selected === s.name ? "border-accent bg-accent-bg" : "border-line bg-panel hover:bg-hover"}`}
                    >
                      <span className="block truncate font-mono text-xs font-semibold">{s.name}</span>
                      <span className="line-clamp-2 block text-[11px] text-muted">{s.description}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="flex flex-col gap-2 md:col-span-8">
            {selected ? (
              <>
                <div className="flex items-center justify-between gap-2 border-b border-line pb-2">
                  <span className="font-mono text-sm font-semibold">{selected}/SKILL.md</span>
                  <span className="flex gap-2">
                    {!isNew && (
                      <button type="button" className="btn btn-sm" onClick={() => void remove()} disabled={busy}>
                        <Trash2 size={13} /> {t("sskill.delete")}
                      </button>
                    )}
                    <button type="button" className="btn btn-sm btn-primary" onClick={() => void save()} disabled={busy || (!isNew && text === original)}>
                      {t("sskill.save")}
                    </button>
                  </span>
                </div>
                <textarea
                  aria-label={t("cfg.skillEditor")}
                  className="min-h-[260px] w-full flex-1 resize-y rounded-xl border border-line bg-panel p-3 font-mono text-xs outline-none focus:border-accent"
                  value={text}
                  spellCheck={false}
                  onChange={(e) => setText(e.target.value)}
                />
              </>
            ) : (
              <div className="p-6 text-center text-sm text-muted">{t("cfg.skillPick")}</div>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}

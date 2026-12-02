import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { botsList, defaultName, validateBotId } from "../../api/bots";
import { errorText } from "../../api/cli";
import { chatHarnessesList } from "../../api/commands";
import { botCreateFromTemplate, proposeBotId, templatesList } from "../../api/dock";
import type { BotTemplateItem } from "../../api/dock-types";
import { useI18n } from "../../lib/i18n";
import { idError } from "../bots/idError";
import { isReady } from "../chat/harness";
import { Empty, Loading, Modal } from "../ui";

export interface NewBotFromTemplateDialogProps {
  onClose: () => void;
  /** Runs after the bot was created, with its id; the nav opens the dock on it. */
  onCreated: (botId: string) => void;
  /** Departments to offer; none means the field is left out. */
  departments?: { id: string; name: string }[];
}

/** A card for each template, then the id, name, department and harness of the new bot. */
export function NewBotFromTemplateDialog({ onClose, onCreated, departments = [] }: NewBotFromTemplateDialogProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const templates = useQuery({ queryKey: ["bot-templates"], queryFn: templatesList, staleTime: 60_000 });
  const bots = useQuery({ queryKey: ["bots"], queryFn: () => botsList(), staleTime: 30_000 });
  const harnesses = useQuery({ queryKey: ["chat-harnesses"], queryFn: chatHarnessesList, staleTime: 10_000 });
  const [picked, setPicked] = useState<BotTemplateItem | null>(null);
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [nameEdited, setNameEdited] = useState(false);
  const [department, setDepartment] = useState("");
  const [harness, setHarness] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const taken = new Set((bots.data?.items ?? []).map((b) => b.id));
  useEffect(() => {
    if (!picked) return;
    setId(proposeBotId(picked.id, new Set((bots.data?.items ?? []).map((b) => b.id))));
    setName("");
    setNameEdited(false);
  }, [picked, bots.data]);

  const problem = id ? validateBotId(id) : "ID is required";
  const exists = taken.has(id);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!picked || problem || exists) return;
    setBusy(true);
    setError(null);
    try {
      await botCreateFromTemplate({
        id,
        template: picked.id,
        name: name.trim() || undefined,
        department: department || undefined,
        harness: harness || undefined,
      });
      await Promise.all([qc.invalidateQueries({ queryKey: ["bots"] }), qc.invalidateQueries({ queryKey: ["chat-sessions"] })]);
      onCreated(id);
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={t("tpl.newFromTemplate")}
      onClose={onClose}
      width={760}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            {t("bots.cancel")}
          </button>
          <button type="submit" form="new-bot-template-form" className="btn btn-primary" disabled={busy || !picked || Boolean(problem) || exists}>
            {busy ? t("tpl.creating") : t("tpl.create")}
          </button>
        </div>
      }
    >
      <form id="new-bot-template-form" onSubmit={submit} className="flex flex-col gap-4" data-testid="new-bot-template">
        {error && (
          <div role="alert" className="whitespace-pre-wrap rounded-lg border border-bad bg-bad-bg p-2 text-xs text-bad">
            {error}
          </div>
        )}
        <div>
          <div className="mb-2 text-xs font-semibold">{t("tpl.pick")}</div>
          {templates.isLoading ? (
            <Loading label={t("tpl.loading")} />
          ) : templates.isError ? (
            <div role="alert" className="text-xs text-bad">{errorText(templates.error)}</div>
          ) : (templates.data ?? []).length === 0 ? (
            <Empty>{t("tpl.empty")}</Empty>
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2" role="radiogroup" aria-label={t("tpl.pick")}>
              {(templates.data ?? []).map((tpl) => (
                <button
                  key={tpl.id}
                  type="button"
                  role="radio"
                  aria-checked={picked?.id === tpl.id}
                  onClick={() => setPicked(tpl)}
                  className={`rounded-xl border p-3 text-left ${picked?.id === tpl.id ? "border-accent bg-accent-bg" : "border-line bg-panel hover:bg-hover"}`}
                >
                  <div className="text-sm font-semibold">{tpl.name}</div>
                  <div className="mt-0.5 text-xs text-muted">{tpl.description}</div>
                  <div className="mt-1 font-mono text-[11px] text-faint">{t("tpl.skills", { list: tpl.skills.join(", ") })}</div>
                </button>
              ))}
            </div>
          )}
        </div>
        {picked && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="block text-xs font-semibold">
              {t("tpl.id")}
              <input
                className="input mt-1 font-mono"
                value={id}
                onChange={(e) => {
                  setId(e.target.value);
                  if (!nameEdited) setName("");
                }}
              />
              {id && (problem || exists) && (
                <span role="alert" className="mt-1 block text-[11px] font-normal text-bad">
                  {problem ? idError(t, problem) : t("tpl.idTaken", { id })}
                </span>
              )}
            </label>
            <label className="block text-xs font-semibold">
              {t("bots.name")}
              <input
                className="input mt-1"
                value={nameEdited ? name : name || picked.name}
                onChange={(e) => {
                  setName(e.target.value);
                  setNameEdited(true);
                }}
                placeholder={defaultName(id)}
              />
            </label>
            {departments.length > 0 && (
              <label className="block text-xs font-semibold">
                {t("tpl.department")}
                <select className="input mt-1" value={department} onChange={(e) => setDepartment(e.target.value)}>
                  <option value="">{t("tpl.noDepartment")}</option>
                  {departments.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className="block text-xs font-semibold">
              {t("tpl.harness")}
              <select className="input mt-1" value={harness} onChange={(e) => setHarness(e.target.value)}>
                <option value="">{t("cfg.harnessDefault")}</option>
                {(harnesses.data ?? []).filter(isReady).map((h) => (
                  <option key={h.name} value={h.name}>
                    {h.display_name} ({h.name})
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
      </form>
    </Modal>
  );
}

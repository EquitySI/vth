import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorText } from "../../api/cli";
import { chatHarnessesList } from "../../api/commands";
import { botCreateFromTemplate, templatesList } from "../../api/dock";
import type { BotTemplateItem } from "../../api/dock-types";
import { Button, Skeleton } from "../../design/primitives";
import { useI18n } from "../../lib/i18n";
import { isReady } from "../chat/harness";
import { Empty, Modal } from "../ui";

export interface NewBotFromTemplateDialogProps {
  onClose: () => void;
  /** Runs after the bot was created, with the id the command made; the nav opens the dock on it. */
  onCreated: (botId: string) => void;
  /** Departments to offer; none means the field is left out. */
  departments?: { id: string; name: string }[];
}

/** New bot (Spec 39 section 8.2, D-130): an optional name and a card for each template; under More, the department and
 * the harness. It asks for no id: `bots create --template` makes it from the name. */
export function NewBotFromTemplateDialog({ onClose, onCreated, departments = [] }: NewBotFromTemplateDialogProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const templates = useQuery({ queryKey: ["bot-templates"], queryFn: templatesList, staleTime: 60_000 });
  const harnesses = useQuery({ queryKey: ["chat-harnesses"], queryFn: chatHarnessesList, staleTime: 10_000 });
  const [pickedId, setPickedId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [more, setMore] = useState(false);
  const [department, setDepartment] = useState("");
  const [harness, setHarness] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // The first template is picked until the person picks another.
  const picked: BotTemplateItem | null = (templates.data ?? []).find((tpl) => tpl.id === pickedId) ?? templates.data?.[0] ?? null;

  const submit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!picked || busy) return;
    setBusy(true);
    setError(null);
    try {
      const bot = await botCreateFromTemplate({
        template: picked.id,
        name: name.trim() || undefined,
        department: department || undefined,
        harness: harness || undefined,
      });
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["bots"] }),
        qc.invalidateQueries({ queryKey: ["departments"] }),
        qc.invalidateQueries({ queryKey: ["chat-sessions"] }),
      ]);
      onCreated(bot.id);
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={t("bots.newBot")}
      onClose={onClose}
      width={760}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" label={t("bots.cancel")} disabled={busy} onPress={onClose} />
          <Button icon="plus" label={t("tpl.create")} busy={busy} disabled={!picked || busy} onPress={() => void submit()} />
        </div>
      }
    >
      <form id="new-bot-template-form" onSubmit={submit} className="flex flex-col gap-4" data-testid="new-bot-template">
        {error && (
          <div role="alert" className="whitespace-pre-wrap rounded-lg border border-bad bg-bad-bg p-2 text-xs text-bad">
            {error}
          </div>
        )}
        {templates.isLoading ? (
          <Skeleton label="Loading the choices" shape="rows" rows={3} />
        ) : templates.isError ? (
          <div role="alert" className="text-xs text-bad">{errorText(templates.error)}</div>
        ) : (templates.data ?? []).length === 0 ? (
          <Empty>{t("tpl.empty")}</Empty>
        ) : (
          <>
            <label className="block text-xs font-semibold">
              {t("bots.name")}
              <input
                className="input mt-1"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={picked?.name ?? ""}
              />
            </label>
            <div>
              <div className="mb-2 text-xs font-semibold">What it does</div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2" role="radiogroup" aria-label="What it does">
                {(templates.data ?? []).map((tpl) => (
                  <button
                    key={tpl.id}
                    type="button"
                    role="radio"
                    aria-checked={picked?.id === tpl.id}
                    onClick={() => setPickedId(tpl.id)}
                    className={`rounded-xl border p-3 text-left ${picked?.id === tpl.id ? "border-accent bg-accent-bg" : "border-line bg-panel hover:bg-hover"}`}
                  >
                    <div className="text-sm font-semibold">{tpl.name}</div>
                    <div className="mt-0.5 text-xs text-muted">{tpl.description}</div>
                    <div className="mt-1 font-mono text-[11px] text-faint">{t("tpl.skills", { list: tpl.skills.join(", ") })}</div>
                  </button>
                ))}
              </div>
            </div>
            <div>
              <Button variant="link" label={more ? "Hide more" : "More"} icon={more ? "chevronUp" : "chevronDown"} pressed={more} onPress={() => setMore((was) => !was)} />
            </div>
            {more && (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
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
          </>
        )}
      </form>
    </Modal>
  );
}

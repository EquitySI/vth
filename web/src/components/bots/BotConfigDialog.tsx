import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { agentSet, botEdit, memorySet, skillDelete, skillSet } from "../../api/bots";
import { ApiError, errorText } from "../../api/cli";
import { chatHarnessesList, chatModels, chatReasoning } from "../../api/commands";
import { profileShow, sessionDelete, sessionRename, sessionsOfBot, soulReset, soulSet } from "../../api/dock";
import type { BotProfile, ProfileFileName } from "../../api/dock-types";
import { useI18n } from "../../lib/i18n";
import { isReady } from "../chat/harness";
import { Loading, Modal, Tabs } from "../ui";
import { ProfileFileEditor } from "../dock/ProfileFileEditor";
import { SharedSkillsDialog } from "../dock/SharedSkillsDialog";
import { newSkillText, SkillsPanel, type SkillDraft } from "../dock/SkillsPanel";

export type Tab = "general" | ProfileFileName | "skills" | "sessions";
const FILES: ProfileFileName[] = ["AGENTS.md", "SOUL.md", "MEMORY.md"];

const isConflict = (e: unknown) => e instanceof ApiError && e.kind === "BOT_CONFLICT";

/** What the dialog needs of a bot: `bots show` and `bots list` rows both have it. */
export interface ConfiguredBot {
  id: string;
  name: string;
  description: string;
  kind: "father" | "bot";
  harness: { name: string | null; model: string | null; reasoning: string | null };
}

export interface BotConfigDialogProps {
  bot: ConfiguredBot;
  /** The tab it opens on; General when none. */
  initialTab?: Tab | undefined;
  onClose: () => void;
}

/** A select over what the harness lists, plus the value the bot has when the list does not name it, so it never shows blank. */
function withCurrent(listed: readonly string[], current: string): string[] {
  return current !== "" && !listed.includes(current) ? [...listed, current] : [...listed];
}

/**
 * The settings of one bot in a popup (spec 39 section 8), shared by the dock's gear and the bot's page: name, harness,
 * model and reasoning (both read from the harness), the three profile files, skills and sessions. Save sends only the
 * commands for what changed, each guarded with `--if-match`.
 */
export function BotConfigDialog({ bot, initialTab = "general", onClose }: BotConfigDialogProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const isFather = bot.kind === "father";
  const profile = useQuery({ queryKey: ["bot-profile", bot.id], queryFn: () => profileShow(bot.id), gcTime: 0, refetchOnWindowFocus: false });
  const [tab, setTab] = useState<Tab>(initialTab);

  const [name, setName] = useState(bot.name);
  const [description, setDescription] = useState(bot.description);
  const [harness, setHarness] = useState(bot.harness.name ?? "");
  const [model, setModel] = useState(bot.harness.model ?? "");
  const [reasoning, setReasoning] = useState(bot.harness.reasoning ?? "");
  const [texts, setTexts] = useState<Partial<Record<ProfileFileName, string>>>({});
  const [shas, setShas] = useState<Partial<Record<ProfileFileName, string>>>({});
  const [conflicts, setConflicts] = useState<Partial<Record<ProfileFileName, boolean>>>({});
  const [drafts, setDrafts] = useState<Record<string, SkillDraft>>({});
  const [deleted, setDeleted] = useState<ReadonlySet<string>>(new Set());
  const [sharedOpen, setSharedOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState(false);

  const loaded = (p: BotProfile, only?: ProfileFileName) => {
    const names = only ? [only] : FILES;
    setTexts((cur) => ({ ...cur, ...Object.fromEntries(names.map((f) => [f, p.files[f].text])) }));
    setShas((cur) => ({ ...cur, ...Object.fromEntries(names.map((f) => [f, p.files[f].sha256])) }));
    setConflicts((cur) => ({ ...cur, ...Object.fromEntries(names.map((f) => [f, false])) }));
  };
  const profileData = profile.data;
  // The drafts start from the first load only: a later refetch must never replace what the person typed.
  const started = useRef(false);
  useEffect(() => {
    if (!profileData || started.current) return;
    started.current = true;
    loaded(profileData);
  }, [profileData]);

  const harnesses = useQuery({ queryKey: ["chat-harnesses"], queryFn: chatHarnessesList, staleTime: 10_000 });
  const models = useQuery({ queryKey: ["chat-models", harness], queryFn: () => chatModels(harness), enabled: Boolean(harness), staleTime: 60_000 });
  const levels = useQuery({ queryKey: ["chat-reasoning", harness, model], queryFn: () => chatReasoning(harness, model || undefined), enabled: Boolean(harness), staleTime: 60_000 });
  const reasoningLevels = levels.data?.items ?? [];
  // The model is one of the harness's own list. Only a harness whose list cannot be read (or names no model) takes a typed name.
  const modelIds = (models.data?.items ?? []).map((m) => m.id).filter((id) => id !== "default");
  const modelNames = new Map((models.data?.items ?? []).map((m) => [m.id, m.name]));
  const modelListed = Boolean(harness) && models.isSuccess && modelIds.length > 0;
  const modelFree = Boolean(harness) && (models.isError || (models.isSuccess && modelIds.length === 0));

  const fileChanged = (f: ProfileFileName) => profileData !== undefined && texts[f] !== undefined && texts[f] !== profileData.files[f].text;
  const changedFiles = FILES.filter(fileChanged);
  const general =
    !isFather &&
    (name.trim() !== bot.name || description !== bot.description || harness !== (bot.harness.name ?? "") || model !== (bot.harness.model ?? "") || reasoning !== (bot.harness.reasoning ?? ""));
  const skillEdits = Object.entries(drafts).filter(([, d]) => d.isNew || d.text !== undefined);
  const dirty = changedFiles.length > 0 || general || skillEdits.length > 0 || deleted.size > 0;
  const overLimit = FILES.some((f) => new TextEncoder().encode(texts[f] ?? "").length > (f === "SOUL.md" ? 16_384 : 65_536));

  const writeFile = async (f: ProfileFileName, ifMatch: string | undefined) => {
    const text = texts[f] ?? "";
    const res = f === "AGENTS.md" ? await agentSet(bot.id, text, ifMatch) : f === "SOUL.md" ? await soulSet(bot.id, text, ifMatch) : await memorySet(bot.id, "MEMORY.md", text, ifMatch);
    setShas((cur) => ({ ...cur, [f]: res.sha256 }));
  };

  /** Runs the commands for what changed. A conflicting file is flagged and never overwritten. */
  const save = async (only?: ProfileFileName) => {
    setSaving(true);
    setError(null);
    setSavedAt(false);
    let failed = false;
    try {
      for (const f of only ? [only] : changedFiles) {
        try {
          await writeFile(f, only ? undefined : shas[f]);
          setConflicts((cur) => ({ ...cur, [f]: false }));
        } catch (e) {
          failed = true;
          if (isConflict(e)) setConflicts((cur) => ({ ...cur, [f]: true }));
          else setError(errorText(e));
        }
      }
      if (!only) {
        for (const [skill, d] of skillEdits) {
          if (deleted.has(skill)) continue;
          try {
            await skillSet(bot.id, skill, d.text, d.isNew ? undefined : d.sha256);
          } catch (e) {
            failed = true;
            setError(isConflict(e) ? t("cfg.conflict", { file: `${skill}/SKILL.md` }) : errorText(e));
          }
        }
        for (const skill of deleted) {
          try {
            await skillDelete(bot.id, skill);
          } catch (e) {
            failed = true;
            setError(errorText(e));
          }
        }
        if (general) {
          try {
            await botEdit(bot.id, {
              ...(name.trim() !== bot.name ? { name: name.trim() } : {}),
              ...(description !== bot.description ? { description } : {}),
              ...(harness !== (bot.harness.name ?? "") && harness ? { harness } : {}),
              ...(model !== (bot.harness.model ?? "") ? (model ? { model } : { clearModel: true }) : {}),
              ...(reasoning !== (bot.harness.reasoning ?? "") ? (reasoning ? { reasoning } : { clearReasoning: true }) : {}),
            });
          } catch (e) {
            failed = true;
            setError(errorText(e));
          }
        }
      }
      await Promise.all([qc.invalidateQueries({ queryKey: ["bots"] }), qc.invalidateQueries({ queryKey: ["bot-profile", bot.id] }), qc.invalidateQueries({ queryKey: ["bots", bot.id] })]);
      if (!failed) {
        setDrafts({});
        setDeleted(new Set());
        setSavedAt(true);
        const fresh = await profile.refetch();
        if (fresh.data) loaded(fresh.data);
      }
    } finally {
      setSaving(false);
    }
  };

  const reloadFile = async (f: ProfileFileName) => {
    const fresh = await profile.refetch();
    if (fresh.data) loaded(fresh.data, f);
  };

  const resetSoul = async () => {
    setSaving(true);
    setError(null);
    try {
      const res = await soulReset(bot.id);
      setTexts((cur) => ({ ...cur, "SOUL.md": res.text }));
      setShas((cur) => ({ ...cur, "SOUL.md": res.sha256 }));
      setConflicts((cur) => ({ ...cur, "SOUL.md": false }));
      await qc.invalidateQueries({ queryKey: ["bot-profile", bot.id] });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setSaving(false);
    }
  };

  const tabs = useMemo(
    () => [
      { id: "general" as Tab, label: t("cfg.tabGeneral") },
      ...FILES.map((f) => ({ id: f as Tab, label: f })),
      { id: "skills" as Tab, label: t("cfg.tabSkills") },
      { id: "sessions" as Tab, label: t("cfg.tabSessions") },
    ],
    [t],
  );

  const label = isFather ? t("bots.chiefOfStaff") : bot.name;
  return (
    <>
      <Modal
        title={t("cfg.title", { name: label })}
        onClose={onClose}
        closeLabel={t("cfg.closeDialog")}
        width={900}
        footer={
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-muted" role="status">
              {savedAt ? t("cfg.saved") : dirty ? t("cfg.unsaved") : ""}
            </span>
            <span className="flex gap-2">
              <button type="button" className="btn" onClick={onClose}>
                {t("cfg.close")}
              </button>
              <button type="button" className="btn btn-primary" onClick={() => void save()} disabled={saving || !dirty || overLimit || profile.isLoading}>
                {saving ? t("cfg.saving") : t("cfg.save")}
              </button>
            </span>
          </div>
        }
      >
        <div className="flex min-h-[420px] flex-col gap-3" data-testid="bot-config-dialog">
          <Tabs value={tab} onChange={setTab} options={tabs} />
          {error && (
            <div role="alert" className="whitespace-pre-wrap rounded-lg border border-bad bg-bad-bg p-2 text-xs text-bad">
              {error}
            </div>
          )}
          {profile.isLoading ? (
            <Loading label={t("cfg.loading")} />
          ) : profile.isError ? (
            <div role="alert" className="text-sm text-bad">
              {errorText(profile.error)}
            </div>
          ) : tab === "general" ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="block text-xs font-semibold">
                {t("bots.name")}
                <input className="input mt-1" value={name} disabled={isFather} onChange={(e) => setName(e.target.value)} />
              </label>
              <div className="text-xs">
                <div className="font-semibold">{t("cfg.template")}</div>
                <div className="mt-2 font-mono text-muted" data-testid="config-template">
                  {profileData?.template ?? t("cfg.noTemplate")}
                </div>
              </div>
              <label className="block text-xs font-semibold sm:col-span-2">
                {t("bots.description")}
                <input className="input mt-1" value={description} disabled={isFather} onChange={(e) => setDescription(e.target.value)} />
              </label>
              {!isFather && (
                <>
                  <label className="block text-xs font-semibold">
                    {t("bots.harness")}
                    <select className="input mt-1" value={harness} onChange={(e) => { setHarness(e.target.value); setModel(""); setReasoning(""); }}>
                      <option value="">{t("cfg.harnessDefault")}</option>
                      {(harnesses.data ?? []).filter((h) => isReady(h) || h.name === harness).map((h) => (
                        <option key={h.name} value={h.name}>
                          {h.display_name} ({h.name})
                        </option>
                      ))}
                    </select>
                  </label>
                  <div>
                    <label className="block text-xs font-semibold">
                      {t("bots.model")}
                      {modelFree ? (
                        <input className="input mt-1 font-mono" value={model} onChange={(e) => setModel(e.target.value)} aria-describedby="cfg-model-note" />
                      ) : (
                        <select className="input mt-1 font-mono" value={model} disabled={!modelListed} onChange={(e) => setModel(e.target.value)}>
                          <option value="">{t("cfg.harnessDefault")}</option>
                          {withCurrent(modelListed ? modelIds : [], model).map((id) => (
                            <option key={id} value={id}>
                              {modelNames.get(id) && modelNames.get(id) !== id ? `${modelNames.get(id)} (${id})` : id}
                            </option>
                          ))}
                        </select>
                      )}
                    </label>
                    {modelFree && (
                      <p id="cfg-model-note" className="mt-1 text-xs text-muted">
                        {t("cfg.modelUnlisted")}
                      </p>
                    )}
                  </div>
                  {reasoningLevels.length > 0 && (
                    <label className="block text-xs font-semibold">
                      {t("settings.reasoning")}
                      <select className="input mt-1" value={reasoning} onChange={(e) => setReasoning(e.target.value)}>
                        <option value="">{t("cfg.harnessDefault")}</option>
                        {withCurrent(reasoningLevels, reasoning).map((l) => (
                          <option key={l} value={l}>
                            {l}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                </>
              )}
            </div>
          ) : tab === "skills" ? (
            <SkillsPanel
              botId={bot.id}
              skills={profileData?.skills ?? []}
              drafts={drafts}
              deleted={deleted}
              onDraft={(skill, d) => setDrafts((cur) => ({ ...cur, [skill]: d }))}
              onAdd={(skill) => setDrafts((cur) => ({ ...cur, [skill]: { text: newSkillText(skill), isNew: true } }))}
              onToggleDelete={(skill) =>
                setDeleted((cur) => {
                  const next = new Set(cur);
                  if (next.has(skill)) next.delete(skill);
                  else next.add(skill);
                  return next;
                })
              }
              onEditShared={() => setSharedOpen(true)}
              disabled={saving}
            />
          ) : tab === "sessions" ? (
            <SessionsPanel botId={bot.id} />
          ) : (
            <ProfileFileEditor
              key={tab}
              file={tab}
              value={texts[tab] ?? ""}
              onChange={(text) => setTexts((cur) => ({ ...cur, [tab]: text }))}
              isDefault={profileData?.files[tab].default && !fileChanged(tab)}
              conflict={conflicts[tab]}
              onReload={() => void reloadFile(tab)}
              onOverwrite={() => void save(tab)}
              onResetDefault={tab === "SOUL.md" ? () => void resetSoul() : undefined}
              disabled={saving}
            />
          )}
        </div>
      </Modal>
      {sharedOpen && <SharedSkillsDialog onClose={() => setSharedOpen(false)} />}
    </>
  );
}

/** The sessions of the bot: Home is kept and only renewed; the others can be renamed and deleted. */
function SessionsPanel({ botId }: { botId: string }) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["chat-sessions", botId], queryFn: () => sessionsOfBot(botId), staleTime: 2_000 });
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["chat-sessions"] });
  if (list.isLoading) return <Loading />;
  const items = list.data ?? [];
  if (items.length === 0) return <div className="p-6 text-center text-sm text-muted">{t("cfg.sessionsEmpty")}</div>;
  return (
    <div className="flex flex-col gap-2" data-testid="config-sessions">
      {error && <div role="alert" className="text-xs text-bad">{error}</div>}
      {items.map((s) => {
        const title = titles[s.id] ?? s.title;
        return (
          <div key={s.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-panel p-2">
            {s.home ? (
              <>
                <span className="min-w-0 flex-1 truncate text-sm font-semibold">{t("dock.home")}</span>
                <span className="text-xs text-muted">{t("cfg.sessionsHome")}</span>
              </>
            ) : (
              <>
                <input
                  className="input min-w-0 flex-1 text-sm"
                  aria-label={t("cfg.sessionRenameLabel", { title: s.title })}
                  value={title}
                  onChange={(e) => setTitles((cur) => ({ ...cur, [s.id]: e.target.value }))}
                />
                {s.home_until && <span className="text-xs text-muted">{t("cfg.sessionHistory")}</span>}
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={title.trim() === "" || title === s.title}
                  onClick={() => {
                    setError(null);
                    void sessionRename(s.id, title.trim()).then(refresh, (e) => setError(errorText(e)));
                  }}
                >
                  {t("cfg.sessionRename")}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    if (!window.confirm(t("cfg.sessionDeleteConfirm", { title: s.title }))) return;
                    setError(null);
                    void sessionDelete(s.id).then(refresh, (e) => setError(errorText(e)));
                  }}
                >
                  {t("cfg.sessionDelete")}
                </button>
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}

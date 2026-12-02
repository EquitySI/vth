import { useQuery } from "@tanstack/react-query";
import { Plus, Trash2, Undo2 } from "lucide-react";
import { useState } from "react";
import { skillShow, validateBotId } from "../../api/bots";
import { errorText } from "../../api/cli";
import type { ProfileSkill } from "../../api/dock-types";
import { useI18n } from "../../lib/i18n";
import { Badge } from "../ui";
import { idError } from "../bots/idError";

/** The text of a new own skill: valid front-matter the person edits. */
export const newSkillText = (name: string) =>
  `---\nname: ${name}\ndescription: Describe when ${name} is used.\n---\n\n# ${name}\n\nSay what to do.\n`;

export interface SkillDraft {
  text: string;
  /** The digest the text was loaded with; missing for a new skill. */
  sha256?: string;
  isNew?: boolean;
}

export interface SkillsPanelProps {
  botId: string;
  /** `profile.skills`: own, shared and built-in. */
  skills: ProfileSkill[];
  drafts: Record<string, SkillDraft>;
  /** Own skills that will be deleted by Save. */
  deleted: ReadonlySet<string>;
  onDraft: (name: string, draft: SkillDraft) => void;
  onAdd: (name: string) => void;
  onToggleDelete: (name: string) => void;
  onEditShared: () => void;
  disabled?: boolean;
}

const chipKey = { own: "cfg.skillOwn", shared: "cfg.skillShared", builtin: "cfg.skillBuiltin" } as const;

/** The skills of one bot: own skills can be added, edited and deleted; shared and built-in ones are read-only. */
export function SkillsPanel({ botId, skills, drafts, deleted, onDraft, onAdd, onToggleDelete, onEditShared, disabled }: SkillsPanelProps) {
  const { t } = useI18n();
  const [selected, setSelected] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const [nameError, setNameError] = useState<string | null>(null);

  const rows: { name: string; description: string; source: ProfileSkill["source"]; isNew: boolean }[] = [
    ...skills.map((s) => ({ name: s.name, description: s.description, source: s.source, isNew: false })),
    ...Object.entries(drafts)
      .filter(([name, d]) => d.isNew && !skills.some((s) => s.name === name))
      .map(([name]) => ({ name, description: "", source: "own" as const, isNew: true })),
  ].sort((a, b) => a.name.localeCompare(b.name));
  const current = rows.find((r) => r.name === selected) ?? null;
  const draft = selected ? drafts[selected] : undefined;
  const readOnly = !current || current.source !== "own" || deleted.has(current.name);

  const detail = useQuery({
    queryKey: ["bots", botId, "skills", selected, current?.source],
    queryFn: () => skillShow(botId, selected as string),
    enabled: Boolean(current) && !current?.isNew,
    staleTime: 5_000,
  });
  const shown = draft?.text ?? detail.data?.text ?? "";

  const add = () => {
    const problem = validateBotId(newName);
    if (problem) return setNameError(idError(t, problem));
    if (rows.some((r) => r.name === newName)) return setNameError(t("cfg.skillExists"));
    onAdd(newName);
    setSelected(newName);
    setNewName("");
    setNameError(null);
  };

  return (
    <div className="grid min-h-[320px] grid-cols-1 gap-4 md:grid-cols-12" data-testid="skills-panel">
      <div className="flex flex-col gap-2 md:col-span-4">
        <div className="flex gap-2">
          <input
            className="input min-w-0 flex-1 font-mono"
            aria-label={t("cfg.skillName")}
            placeholder="weekly-report"
            value={newName}
            disabled={disabled}
            onChange={(e) => {
              setNewName(e.target.value.toLowerCase());
              setNameError(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                add();
              }
            }}
          />
          <button type="button" className="btn btn-sm" onClick={add} disabled={disabled || !newName}>
            <Plus size={13} /> {t("cfg.skillAdd")}
          </button>
        </div>
        {nameError && <div role="alert" className="text-xs text-bad">{nameError}</div>}
        <ul className="flex max-h-[360px] flex-col gap-1 overflow-y-auto">
          {rows.map((r) => (
            <li key={`${r.source}:${r.name}`}>
              <button
                type="button"
                onClick={() => setSelected(r.name)}
                aria-current={selected === r.name ? "true" : undefined}
                className={`flex w-full flex-col rounded-xl border p-2 text-left ${selected === r.name ? "border-accent bg-accent-bg" : "border-line bg-panel hover:bg-hover"} ${deleted.has(r.name) ? "opacity-50" : ""}`}
              >
                <span className="flex items-center justify-between gap-2">
                  <span className="truncate font-mono text-xs font-semibold">{r.name}</span>
                  <Badge kind={r.source === "own" ? "accent" : ""}>{t(chipKey[r.source])}</Badge>
                </span>
                <span className="line-clamp-2 text-[11px] text-muted">{r.isNew ? t("cfg.skillNew") : r.description}</span>
              </button>
            </li>
          ))}
        </ul>
        <button type="button" className="btn btn-sm" onClick={onEditShared}>
          {t("cfg.editShared")}
        </button>
      </div>
      <div className="flex flex-col gap-2 md:col-span-8">
        {!current ? (
          <div className="p-6 text-center text-sm text-muted">{t("cfg.skillPick")}</div>
        ) : (
          <>
            <div className="flex items-center justify-between gap-2 border-b border-line pb-2">
              <span className="font-mono text-sm font-semibold">{current.name}/SKILL.md</span>
              {current.source === "own" && (
                <button type="button" className="btn btn-sm" onClick={() => onToggleDelete(current.name)} disabled={disabled}>
                  {deleted.has(current.name) ? <Undo2 size={13} /> : <Trash2 size={13} />}{" "}
                  {deleted.has(current.name) ? t("cfg.skillKeep") : t("cfg.skillDelete")}
                </button>
              )}
            </div>
            {deleted.has(current.name) && <div className="text-xs text-warn">{t("cfg.skillWillDelete")}</div>}
            {current.source !== "own" && <div className="text-xs text-muted">{t("cfg.skillReadOnly")}</div>}
            {detail.isError && <div role="alert" className="text-xs text-bad">{errorText(detail.error)}</div>}
            <textarea
              aria-label={t("cfg.skillEditor")}
              className="min-h-[260px] w-full flex-1 resize-y rounded-xl border border-line bg-panel p-3 font-mono text-xs outline-none focus:border-accent"
              value={shown}
              readOnly={readOnly}
              disabled={disabled}
              spellCheck={false}
              onChange={(e) =>
                onDraft(current.name, { text: e.target.value, sha256: draft?.sha256 ?? detail.data?.sha256, isNew: draft?.isNew ?? current.isNew })
              }
            />
          </>
        )}
      </div>
    </div>
  );
}

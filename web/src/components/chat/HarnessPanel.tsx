import { useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Settings as SettingsIcon } from "lucide-react";
import { useState } from "react";
import { errorText } from "../../api/cli";
import { type HarnessInfo, chatHarnessSet } from "../../api/commands";
import { useI18n } from "../../lib/i18n";
import { Badge, Modal } from "../ui";
import { isReady } from "./harness";

/** A command shown as code, with a button that copies it. */
export function CopyCommand({ text }: { text: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };
  return (
    <span className="inline-flex items-center gap-1.5">
      <code className="rounded bg-bg px-1.5 py-0.5 font-mono text-[11px]">{text}</code>
      <button type="button" className="iconbtn text-muted hover:text-fg" onClick={() => void copy()} aria-label={t("chat.copyCommand", { command: text })}>
        {copied ? <Check size={12} /> : <Copy size={12} />}
      </button>
    </span>
  );
}

/**
 * The settings of one harness; web and desktop only. The default model and enabled state are saved
 * here; the program path and extra arguments are shown read-only, because only a command the person
 * types on their own terminal may set them (Spec 29 section 3 rule 5).
 */
function SettingsForm({ harness, onDone }: { harness: HarnessInfo; onDone: () => void }) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const [model, setModel] = useState(harness.default_model ?? "");
  const [enabled, setEnabled] = useState(harness.enabled);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await chatHarnessSet(harness.name, { model: model || null, enabled });
      await qc.invalidateQueries({ queryKey: ["chat-harnesses"] });
      await qc.invalidateQueries({ queryKey: ["chat-models", harness.name] });
      onDone();
    } catch (e) {
      setError(t("chat.saveFailed", { error: errorText(e) }));
    } finally {
      setSaving(false);
    }
  };

  const id = `harness-${harness.name}`;
  return (
    <div className="mt-2 space-y-3 rounded-lg border border-line p-3 text-xs">
      <div>
        <span id={`${id}-path`} className="mb-1 block font-medium text-muted">{t("chat.binaryPath")}</span>
        <code aria-labelledby={`${id}-path`} className="block rounded bg-bg px-1.5 py-1 font-mono text-[11px]">
          {harness.path || t("chat.notFound")}
        </code>
      </div>
      <label className="block">
        <span className="mb-1 block font-medium text-muted">{t("chat.defaultModel")}</span>
        <input value={model} onChange={(e) => setModel(e.target.value)} className="input w-full text-xs" />
      </label>
      <div>
        <span id={`${id}-args`} className="mb-1 block font-medium text-muted">{t("chat.extraArgs")}</span>
        <code aria-labelledby={`${id}-args`} className="block rounded bg-bg px-1.5 py-1 font-mono text-[11px]">
          {harness.extra_args.length > 0 ? harness.extra_args.join(" ") : t("chat.noExtraArgs")}
        </code>
        <span className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
          {t("chat.programOnTerminal")} <CopyCommand text={`vth chat harnesses set ${harness.name} --path PATH --arg FLAG`} />
        </span>
      </div>
      <div className="flex items-center gap-2">
        <input type="checkbox" id={`${id}-enabled`} checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
        <label htmlFor={`${id}-enabled`}>{t("chat.enableHarness")}</label>
      </div>
      {error && (
        <div role="alert" className="text-bad">
          {error}
        </div>
      )}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onDone} className="btn text-xs">
          {t("bots.cancel")}
        </button>
        <button type="button" onClick={() => void save()} disabled={saving} className="btn btn-primary text-xs">
          {t(saving ? "schedules.saving" : "chat.saveSettings")}
        </button>
      </div>
    </div>
  );
}

function HarnessRow({ h, selected, onSelect }: { h: HarnessInfo; selected: boolean; onSelect: (name: string) => void }) {
  const { t, locale } = useI18n();
  const [editing, setEditing] = useState(false);
  const failed = h.last_turn && !h.last_turn.ok ? h.last_turn : null;
  return (
    <li className="rounded-lg border border-line p-3" data-testid={`harness-${h.name}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-fg">{h.display_name}</span>
        <Badge kind={isReady(h) ? "up" : "warn"}>{t(`chat.status.${h.status}`)}</Badge>
        {h.version && <span className="font-mono text-[11px] text-muted">{h.version}</span>}
        <span className="ml-auto flex items-center gap-1">
          {isReady(h) && !selected && (
            <button type="button" className="btn btn-sm text-xs" onClick={() => onSelect(h.name)}>
              {t("chat.useHarness")}
            </button>
          )}
          {selected && <span className="text-[11px] text-accent">{t("chat.inUse")}</span>}
          <button type="button" className="iconbtn text-muted hover:text-fg" onClick={() => setEditing(!editing)} aria-label={t("chat.settingsTitle", { name: h.display_name })}>
            <SettingsIcon size={14} />
          </button>
        </span>
      </div>
      <div className="mt-1.5 text-[11px] text-muted">
        {h.login_hint ? (
          <span className="flex flex-wrap items-center gap-1.5">
            {t("chat.signInOnPc")} <CopyCommand text={h.login_hint} />
          </span>
        ) : (
          t("chat.noLoginHint")
        )}
      </div>
      {failed && (
        <div className="mt-1.5 text-[11px] text-bad">
          {t("chat.lastFailed", {
            at: new Date(failed.at).toLocaleString(locale),
            reason: failed.message ?? failed.code ?? t("chat.unknownReason"),
          })}
        </div>
      )}
      {editing && <SettingsForm harness={h} onDone={() => setEditing(false)} />}
    </li>
  );
}

/** Every harness with its state, its sign-in command to copy, its last failure and its settings. */
export function HarnessPanel({ harnesses, selected, onSelect, onClose }: { harnesses: HarnessInfo[]; selected: string | null; onSelect: (name: string) => void; onClose: () => void }) {
  const { t } = useI18n();
  return (
    <Modal title={t("chat.harnesses")} onClose={onClose} width={620}>
      {harnesses.length === 0 ? (
        <p className="text-xs text-muted">{t("chat.noHarnesses")}</p>
      ) : (
        <ul className="space-y-2">
          {harnesses.map((h) => (
            <HarnessRow key={h.name} h={h} selected={h.name === selected} onSelect={onSelect} />
          ))}
        </ul>
      )}
    </Modal>
  );
}

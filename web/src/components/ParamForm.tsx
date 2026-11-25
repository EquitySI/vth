import type { Schemas } from "../api/client";
import { useI18n } from "../lib/i18n";

type Param = Schemas["ParamModel"];

/** A form generated from an alpha's parameter specs (no per-alpha code). */
export function ParamForm({
  params,
  values,
  onChange,
}: {
  params: Param[];
  values: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
}) {
  const { t } = useI18n();
  if (!params.length) return <div className="text-sm text-muted">{t("paramForm.none")}</div>;
  const set = (name: string, value: unknown) => onChange({ ...values, [name]: value });
  return (
    <div className="space-y-2">
      {params.map((p) => {
        const value = values[p.name] ?? p.default;
        return (
          <label key={p.name} className="block text-sm">
            <span className="mb-0.5 block text-xs text-muted">
              {p.name} <span className="opacity-60">({p.type})</span>
            </span>
            {p.type === "bool" ? (
              <input
                type="checkbox"
                checked={Boolean(value)}
                onChange={(e) => set(p.name, e.target.checked)}
              />
            ) : p.type === "choice" ? (
              <select
                className="input"
                value={String(value)}
                onChange={(e) => set(p.name, e.target.value)}
              >
                {(p.choices ?? []).map((c) => (
                  <option key={String(c)}>{String(c)}</option>
                ))}
              </select>
            ) : p.type === "int" || p.type === "float" ? (
              <input
                className="input"
                type="number"
                step={p.type === "int" ? 1 : "any"}
                value={value === "" ? "" : Number(value)}
                onChange={(e) =>
                  set(p.name, e.target.value === "" ? "" : Number(e.target.value))
                }
              />
            ) : (
              <input
                className="input"
                value={String(value ?? "")}
                onChange={(e) => set(p.name, e.target.value)}
              />
            )}
          </label>
        );
      })}
    </div>
  );
}

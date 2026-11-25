import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { type AccountView, type AuthStep, addAccount, authAccount, type Descriptor, type FieldSpec, keys } from "../../api/connectors";
import { errorText } from "../../api/cli";
import { type Translate, useI18n } from "../../lib/i18n";

const OTP_PATTERN = "^[0-9]{6}$";

/** Whether `value` satisfies the field: required, `select` options and `pattern` (the server checks again). */
function fieldProblem(t: Translate, f: FieldSpec, value: string): string | null {
  if (!value) return f.required ? t("connectors.fieldRequired", { label: f.label }) : null;
  if (f.kind === "select" && !f.options.includes(value)) return t("connectors.fieldOneOf", { label: f.label, options: f.options.join(", ") });
  const pattern = f.pattern || (f.kind === "otp" ? OTP_PATTERN : null);
  if (pattern) {
    try {
      if (!new RegExp(`^(?:${pattern.replace(/^\^/, "").replace(/\$$/, "")})$`).test(value)) return t("connectors.fieldFormat", { label: f.label });
    } catch {
      /* a pattern the browser cannot read is left to the server */
    }
  }
  return null;
}

/** "in 4m 59s" for the seconds left; "expired" at zero. */
function countdown(t: Translate, seconds: number): string {
  if (seconds <= 0) return t("connectors.expired");
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return m ? t("connectors.inMinutes", { m, s }) : t("connectors.inSeconds", { s });
}

function Expiry({ at }: { at: string }) {
  const { t } = useI18n();
  const [seconds, setSeconds] = useState(() => Math.round((Date.parse(at) - Date.now()) / 1000));
  useEffect(() => {
    setSeconds(Math.round((Date.parse(at) - Date.now()) / 1000));
    const t = setInterval(() => setSeconds(Math.round((Date.parse(at) - Date.now()) / 1000)), 1000);
    return () => clearInterval(t);
  }, [at]);
  if (!Number.isFinite(seconds)) return <p className="text-muted">{t("connectors.expires", { at })}</p>;
  return <p className="text-muted">{t("connectors.expires", { at })} ({countdown(t, seconds)})</p>;
}

function Field({ spec, value, onChange, id }: { spec: FieldSpec; value: string; onChange: (v: string) => void; id: string }) {
  const { t } = useI18n();
  const common = { id, name: spec.name, className: "input", required: spec.required, "aria-describedby": spec.help ? `${id}-help` : undefined };
  let control;
  if (spec.kind === "select") {
    control = (
      <select {...common} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t("connectors.choose")}</option>
        {spec.options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    );
  } else if (spec.kind === "otp") {
    control = (
      <input {...common} type="text" inputMode="numeric" autoComplete="off" maxLength={6} pattern={spec.pattern || OTP_PATTERN}
        placeholder={spec.placeholder} value={value} onChange={(e) => onChange(e.target.value.replace(/\D/g, ""))} />
    );
  } else {
    const hidden = spec.kind === "password" || spec.kind === "secret" || spec.secret;
    control = (
      <input {...common} type={hidden ? "password" : "text"} autoComplete="off" pattern={spec.pattern || undefined}
        placeholder={spec.placeholder} value={value} onChange={(e) => onChange(e.target.value)} />
    );
  }
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="font-medium">{spec.label}</label>
      {control}
      {spec.help && <small id={`${id}-help`} className="text-muted">{spec.help}</small>}
    </div>
  );
}

/** Renders the current `AuthStep` of a connector descriptor and posts it. Nothing here depends on the venue:
 *  titles, fields, kinds, options and patterns all come from the descriptors. Entered values live in this
 *  component's state until the request returns, then are cleared. */
export function AuthWizard({ connector, existing, onFinished }: { connector: Descriptor; existing?: AccountView; onFinished: (key: string) => void }) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const uid = useId();
  const steps = connector.auth_steps;
  const total = steps.filter((s) => s.kind !== "complete").length;
  const pending = existing?.pending ? steps.find((s) => s.id === existing.pending?.step_id) : undefined;
  const [step, setStep] = useState<AuthStep | null>(() => (pending ? { ...pending, expires_at: existing?.pending?.expires_at ?? pending.expires_at } : (steps[0] ?? null)));
  const [key, setKey] = useState<string | null>(existing?.key ?? null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [name, setName] = useState("main");
  const [env, setEnv] = useState<"sandbox" | "live">("sandbox");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);

  if (done) return <p role="status">{t("connectors.authenticated", { key: done })}</p>;
  if (!step) return <p role="alert">{t("connectors.noSteps")}</p>;

  const adding = key === null;
  const index = Math.max(0, steps.findIndex((s) => s.id === step.id)) + 1;
  const valueOf = (f: FieldSpec) => values[f.name] ?? f.default ?? "";
  const payload = () => Object.fromEntries(step.fields.map((f) => [f.name, valueOf(f)]));
  const missing = (): string | null => {
    for (const f of step.fields) {
      const p = fieldProblem(t, f, valueOf(f));
      if (p) return p;
    }
    if (adding && !/^[A-Za-z0-9_-]+$/.test(name)) return t("connectors.accountNameRule");
    return null;
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problem = missing();
    if (problem) return setError(problem);
    setBusy(true);
    setError("");
    try {
      let result;
      if (adding) {
        const k = await addAccount(connector.id, name, env, payload());
        setKey(k);
        result = await authAccount(k);
      } else {
        result = await authAccount(key, payload());
      }
      setValues({});
      void qc.invalidateQueries({ queryKey: keys.accounts() });
      if (result.authenticated || !result.step) {
        setDone(result.key);
        onFinished(result.key);
      } else {
        setStep(result.step);
      }
    } catch (err) {
      setValues({});
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" aria-labelledby={`${uid}-title`} noValidate>
      <div>
        <p className="text-xs text-muted">{t("connectors.stepOf", { index, total })}</p>
        <h3 id={`${uid}-title`} className="text-base font-semibold">{step.title}</h3>
        {step.description && <p className="text-muted">{step.description}</p>}
        {step.expires_at && <Expiry at={step.expires_at} />}
        {step.hint && <p className="mt-1 text-accent">{step.hint}</p>}
      </div>
      {adding && (
        <>
          <div className="flex flex-col gap-1">
            <label htmlFor={`${uid}-account`} className="font-medium">{t("connectors.accountName")}</label>
            <input id={`${uid}-account`} className="input" value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={`${uid}-env`} className="font-medium">{t("connectors.environment")}</label>
            <select id={`${uid}-env`} className="input" value={env} onChange={(e) => setEnv(e.target.value as "sandbox" | "live")}>
              {connector.capabilities.environments.map((x) => <option key={x} value={x.toLowerCase()}>{x.toLowerCase()}</option>)}
            </select>
          </div>
        </>
      )}
      {step.fields.map((f) => (
        <Field key={`${step.id}:${f.name}`} id={`${uid}-${f.name}`} spec={f} value={valueOf(f)} onChange={(v) => setValues({ ...values, [f.name]: v })} />
      ))}
      <div aria-live="polite" className="text-bad whitespace-pre-wrap">{error}</div>
      <div><button className="btn btn-primary" type="submit" disabled={busy}>{t(busy ? "connectors.working" : step.kind === "challenge" ? "connectors.verify" : "connectors.continue")}</button></div>
    </form>
  );
}

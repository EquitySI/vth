import { useEffect, useReducer, useRef } from "react";
import type { SignInAnswer, SignInApi } from "../../api/connectors";
import type { ConnectorField } from "../../design/contract/connectors";
import { Button, Dialog, Notice, SecretField, Select, Skeleton, Stack, Text, TextField } from "../../design/primitives";
import { toErrorView } from "../shared/resource";
import { wayWord } from "./otp";
import { checkStep, initialSignIn, signInReducer } from "./signin";

// Sign-in (PC): the venue's own steps, one `connectors auth` for each. The first call sends nothing typed (the account
// already holds its credentials); a venue that asks for a one-time code shows it as the next step. The values go to the
// PC only, on stdin, and are cleared when the answer is back.

export interface SignInDialogProps {
  api: SignInApi;
  accountKey: string;
  onSignedIn: () => void;
  onClose: () => void;
}

function Input({ field, value, error, disabled, onChange }: { field: ConnectorField; value: string; error: string | undefined; disabled: boolean; onChange: (value: string) => void }) {
  if (field.kind === "otp") {
    return <TextField label={field.label} value={value} onChange={(text) => onChange(text.replace(/\D/g, ""))} hint={field.help || undefined} error={error} disabled={disabled} placeholder={field.placeholder || undefined} inputMode="numeric" autoComplete="one-time-code" maxLength={6} mono large />;
  }
  if (field.kind === "select" && !field.secret) {
    return (
      <Select
        label={field.label}
        value={value}
        onChange={onChange}
        hint={field.help || undefined}
        error={error}
        disabled={disabled}
        placeholder={field.placeholder || undefined}
        options={(field.options ?? []).map((option) => ({ value: option, label: wayWord(option) }))}
      />
    );
  }
  return field.secret ? (
    <SecretField label={field.label} value={value} onChange={onChange} hint={field.help || undefined} error={error} disabled={disabled} placeholder={field.placeholder || undefined} />
  ) : (
    <TextField label={field.label} value={value} onChange={onChange} hint={field.help || undefined} error={error} disabled={disabled} placeholder={field.placeholder || undefined} mono />
  );
}

export function SignInDialog({ api, accountKey, onSignedIn, onClose }: SignInDialogProps) {
  const [ui, dispatch] = useReducer(signInReducer, initialSignIn);
  const started = useRef(false);

  const apply = (answer: SignInAnswer) => {
    if (answer.step) {
      dispatch({ type: "step", step: answer.step });
    } else {
      dispatch({ type: "done" });
      onSignedIn();
    }
  };

  useEffect(() => {
    if (started.current) {
      return;
    }
    started.current = true;
    api.pending(accountKey).then(
      (pending) => (pending ? dispatch({ type: "step", step: pending }) : api.step(accountKey).then(apply, (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }))),
      (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the first read runs once
  }, []);

  const send = () => {
    if (ui.phase !== "asking" || !ui.step) {
      return;
    }
    const problems = checkStep(ui.step, ui.values);
    if (problems.length > 0) {
      dispatch({ type: "invalid", problems });
      return;
    }
    const typed = Object.fromEntries(ui.step.fields.map((field) => [field.name, (ui.values[field.name] ?? "").trim()]));
    dispatch({ type: "sending" });
    api.step(accountKey, typed).then(apply, (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }));
  };

  const sending = ui.phase === "sending";
  const problem = (field: string) => ui.problems.find((item) => item.field === field)?.message;
  const unplaced = ui.problems.filter((item) => !ui.step?.fields.some((field) => field.name === item.field));
  return (
    <Dialog
      title={`Sign in ${accountKey}`}
      icon="key"
      onClose={onClose}
      dismissible={!sending}
      actions={
        ui.phase === "done" ? (
          <Button variant="primary" label="Close" onPress={onClose} />
        ) : (
          <>
            <Button variant="secondary" label="Cancel" disabled={sending} onPress={onClose} />
            <Button variant="primary" label={sending ? "Signing in..." : ui.step?.kind === "challenge" ? "Verify" : "Sign in"} busy={sending} disabled={sending || ui.step === null} onPress={send} />
          </>
        )
      }
    >
      <Stack gap={3}>
        {ui.refusal ? (
          <Notice tone="danger" title="The sign-in was not completed">
            {ui.problems.length > 0 ? `${ui.refusal}. Fix the fields marked below and try again.` : `${ui.refusal} Try again.`}
          </Notice>
        ) : null}
        {unplaced.map((item) => (
          <Notice key={`${item.field}-${item.message}`} tone="danger" title={item.field || "Sign-in"}>
            {item.message}
          </Notice>
        ))}
        {ui.phase === "done" ? (
          <Notice tone="success" title={`${accountKey} is signed in`}>
            Its balances, open orders and fills can be read now.
          </Notice>
        ) : ui.step === null ? (
          ui.refusal ? null : <Skeleton label="Signing in" shape="rows" rows={2} />
        ) : (
          <>
            <Stack gap={1}>
              <Text weight="medium">{ui.step.title}</Text>
              {ui.step.description ? <Text size="sm" tone="muted">{ui.step.description}</Text> : null}
              {ui.step.hint ? <Text size="sm">{ui.step.hint}</Text> : null}
            </Stack>
            {ui.step.fields.map((field) => (
              <Input key={`${ui.step?.id}-${field.name}`} field={field} value={ui.values[field.name] ?? ""} error={problem(field.name)} disabled={sending} onChange={(value) => dispatch({ type: "value", name: field.name, value })} />
            ))}
          </>
        )}
      </Stack>
    </Dialog>
  );
}

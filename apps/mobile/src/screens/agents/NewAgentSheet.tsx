import type { ReactNode } from "react";
import type { BotTemplateInfo } from "../../api/types";
import type { ScreenState } from "../../design/contract/common";
import { own } from "../../design/i18n";
import { Avatar, BottomSheet, Button, GroupList, Notice, Section, Skeleton, Stack, Text, TextArea, TextField, useT } from "../../design/primitives";
import { useModelSheet } from "../chat/ModelSheet";
import { engineToStart } from "../chat/newChat";
import { harnessIn, levelName, modelIn } from "../chat/modelSheet";
import type { Engines } from "../chat/useEngines";
import { problemsOf, type NewAgentUi } from "./newAgent";
import { NAME_LIMIT } from "./page";
import { artOf } from "./TeamView";

// New agent as a sheet over the list: first what it starts from, then its name, what it does and its model. The model is
// chosen as in the sheet of the composer. One sheet for all of it: each step says what stands in it.

export interface NewAgentSheetProps {
  ui: NewAgentUi;
  roles: ScreenState<readonly BotTemplateInfo[]>;
  engines: Engines;
  /** The names of the other agents. */
  taken: readonly string[];
  onUi: (part: Partial<NewAgentUi>) => void;
  onRole: (role: BotTemplateInfo | null) => void;
  onCreate: () => unknown;
  onRetryRoles: () => void;
  onClose: () => void;
}

function Roles({ roles, onRole, onRetryRoles }: Pick<NewAgentSheetProps, "roles" | "onRole" | "onRetryRoles">): ReactNode {
  const open = (roles.data ?? []).filter((role) => role.available);
  return (
    <Stack gap={4}>
      <GroupList label="Start from" rows={[{ id: "blank", title: "Blank agent", second: "You choose its name and say what it does", wrap: true, onPress: () => onRole(null) }]} />
      {roles.status === "loading" ? (
        <Skeleton label="Loading the roles" shape="grouped" rows={4} slow={roles.slow} />
      ) : roles.data === null ? (
        <Notice tone="danger" title="The roles did not load" action={{ label: "Try again", onPress: onRetryRoles }}>
          {`${roles.error?.message ?? "The computer did not answer."} You can still start with a blank agent.`}
        </Notice>
      ) : open.length > 0 ? (
        <Section label="Start from a role" count={open.length}>
          <GroupList
            label="Start from a role"
            rows={open.map((role) => ({ id: role.id, lead: <Avatar name={role.name} art={artOf(role)} />, title: own(role.name), second: own(role.description), meta: own(role.department), wrap: true, onPress: () => onRole(role) }))}
          />
        </Section>
      ) : null}
    </Stack>
  );
}

export function NewAgentSheet(props: NewAgentSheetProps) {
  const { ui, engines, taken, onUi, onCreate, onClose } = props;
  const t = useT();
  const harnesses = engines.harnesses ?? [];
  const engine = ui.engine ?? engineToStart(harnesses, null, { harness: null, model: null });
  const modelStep = useModelSheet({ harnesses, value: engine, loading: engines.loading, onEngine: (next) => onUi({ engine: next }), onClose: () => onUi({ step: "form" }) });
  if (ui.step === "role") {
    return (
      <BottomSheet step="role" title="New agent" onClose={onClose}>
        <Roles {...props} />
      </BottomSheet>
    );
  }
  if (ui.step === "model") {
    return <BottomSheet {...modelStep} />;
  }
  const problems = problemsOf(ui, taken);
  const shown = ui.tried ? problems : { name: null, description: null };
  const model = modelIn(harnessIn(harnesses, engine.harness), engine.model);
  const chosen = [model?.name ?? engine.model ?? engine.harness, engine.level === null ? null : levelName(engine.level)].filter((part) => part !== null).join(" · ");
  return (
    <BottomSheet
      step="form"
      title="New agent"
      subtitle={ui.role ? `From the role ${own(ui.role.name)}` : undefined}
      onClose={onClose}
      back={ui.creating ? undefined : () => onUi({ step: "role", failure: null, tried: false })}
      dismissible={!ui.creating}
      footer={<Button fill label={ui.failure ? "Try again" : "Create"} busy={ui.creating} onPress={onCreate} />}
    >
      <Stack gap={4}>
        {ui.failure ? (
          <Notice tone={ui.failure.open ? "warning" : "danger"} title={ui.failure.open ? "Not confirmed" : "The agent was not created"}>
            {ui.failure.text}
          </Notice>
        ) : null}
        <TextField label={t("Name")} value={ui.name} onChange={(name) => onUi({ name })} placeholder={t("Name the agent")} error={shown.name ?? undefined} disabled={ui.creating} maxLength={NAME_LIMIT} />
        <TextArea
          label={t("What it does")}
          rows={3}
          value={ui.description}
          onChange={(description) => onUi({ description })}
          placeholder={t("Who it is and what it does")}
          error={shown.description ?? undefined}
          disabled={ui.creating}
        />
        <GroupList label="How it answers" rows={[{ id: "model", title: "Model", value: ui.engine === null ? "Chat default" : chosen, disabled: ui.creating, onPress: () => onUi({ step: "model" }) }]} />
        <Text size="sm" tone="muted">You can change all of it later.</Text>
      </Stack>
    </BottomSheet>
  );
}

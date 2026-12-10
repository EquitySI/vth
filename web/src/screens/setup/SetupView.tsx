import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { SetupView as SetupData } from "../../design/contract/setup";
import {
  Button,
  Card,
  Code,
  Columns,
  KeyValue,
  Notice,
  Screen,
  Skeleton,
  Stack,
  Steps,
  Text,
  TextField,
} from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { CHECK_STEPS, canSave, homeProblem, programProblem, verdictOf, type SetupForm } from "./setup";

// S-32: Setup (Spec 16 section 18.29, desktop app only, no rail, tabs, panel or dock): choose the vth
// program the app runs and the home folder it keeps its data in. A pure view of the status the app reports
// and of the form; the container runs `app_status` and `app_set_config`.

export interface SetupViewProps {
  state: ScreenState<SetupData>;
  form: SetupForm;
  onCli: (value: string) => void;
  onHome: (value: string) => void;
  /** Save both paths and check the program. */
  onSave: () => void;
  /** The system dialogs that pick the vth file and the home folder (the desktop app opens them). */
  onBrowseCli: () => void;
  onBrowseHome: () => void;
  /** More cards under the choice: the update check. */
  extra?: ReactNode;
  /** Leave Setup for the workspace. */
  onOpen: () => void;
  onRetry: () => void;
}

export function SetupView(props: SetupViewProps) {
  const { state } = props;
  return (
    <Screen title="Setup" subtitle="The desktop app runs the vth program on this PC. Say which one, and where its data lives.">
      {state.status === "loading" ? (
        <Stack gap={4}>
          <Skeleton label="Looking for the vth program" slow={state.slow} shape="detail" rows={2} />
          <Skeleton label="Loading the home folder" shape="rows" rows={2} />
        </Stack>
      ) : !state.data ? (
        <ErrorNotice
          title="The app could not report its setup"
          error={
            state.error ?? {
              code: "APP_ERROR",
              message: "The desktop app did not answer.",
              problems: [],
              retryable: true,
              command: null,
            }
          }
          onRetry={props.onRetry}
        />
      ) : (
        <Stack gap={4}>
          <Columns main={<Choose {...props} data={state.data} />} side={<Help />} ratio="3:2" />
          {props.extra}
        </Stack>
      )}
    </Screen>
  );
}

function Choose({ data, form, onCli, onHome, onSave, onOpen, onBrowseCli, onBrowseHome }: SetupViewProps & { data: SetupData }) {
  const verdict = verdictOf(data);
  const cliProblem = form.tried ? (programProblem(form.cli) ?? undefined) : undefined;
  const homeProblemText = form.tried ? (homeProblem(form.home) ?? undefined) : undefined;
  return (
    <Stack gap={4}>
      <Card title="The vth program">
        <Stack gap={4}>
          {form.problem ? (
            <Notice tone="danger" title="The choice was not saved">
              <Stack gap={2}>
                <Text>{form.problem}</Text>
                <Text>Nothing was changed. Check that the folder exists and that you may write to it, then try again.</Text>
              </Stack>
            </Notice>
          ) : null}
          <Stack direction="row" gap={2} align="start">
            <TextField
              label="vth program"
              value={form.cli}
              onChange={onCli}
              mono
              disabled={form.busy}
              placeholder="/home/user/.local/bin/vth"
              hint="The full path of the file the app runs. The app never runs anything else."
              error={cliProblem}
            />
            <Button variant="secondary" label="Browse" context="vth program" icon="file" disabled={form.busy} onPress={onBrowseCli} />
          </Stack>
          <Stack direction="row" gap={2} align="start">
            <TextField
              label="Home folder"
              value={form.home}
              onChange={onHome}
              mono
              disabled={form.busy}
              placeholder="/home/user/vt"
              hint="Where Vector Trading keeps its alphas, data and runs. It is made if it does not exist."
              error={homeProblemText}
            />
            <Button variant="secondary" label="Browse" context="home folder" icon="file" disabled={form.busy} onPress={onBrowseHome} />
          </Stack>
          <Stack direction="row" gap={2} wrap align="center">
            <Button
              label={form.busy ? "Checking..." : "Save and check"}
              icon="check"
              busy={form.busy}
              disabled={form.busy || (form.tried && !canSave(form))}
              onPress={onSave}
            />
            {verdict === "answers" && !form.busy ? <Button variant="secondary" label="Open Vector Trading" icon="arrowRight" onPress={onOpen} /> : null}
          </Stack>
        </Stack>
      </Card>
      {form.busy ? (
        <Card title="Checking the program">
          <Steps
            label="Steps of the check"
            steps={CHECK_STEPS.map((step, index) => ({ ...step, state: index === 0 ? "done" : index === 1 ? "running" : "waiting" }))}
          />
        </Card>
      ) : (
        <Verdict data={data} />
      )}
    </Stack>
  );
}

function Verdict({ data }: { data: SetupData }) {
  const verdict = verdictOf(data);
  if (verdict === "none") {
    return (
      <Notice tone="info" icon="terminal" title="Choose the vth program">
        The app has not found a vth program on this PC. Paste the path of the one you installed, then press Save and check.
      </Notice>
    );
  }
  if (verdict === "silent") {
    return (
      <Notice tone="danger" title="This program did not answer">
        {`${data.cli ?? ""} did not answer to the version command. Check that the path is right and that the file runs: type vth version in a terminal. Then fix the path above and press Save and check.`}
      </Notice>
    );
  }
  return (
    <Card title="This program answers" actions={<Text tone="success" weight="medium">Ready</Text>}>
      <KeyValue
        items={[
          { label: "Version", value: data.version?.version ?? "-" },
          { label: "Engine", value: data.version?.engine ?? "-" },
          { label: "Python", value: data.version?.python ?? "-" },
        ]}
      />
    </Card>
  );
}

function Help() {
  return (
    <Card title="Find the program">
      <Stack gap={3}>
        <Text tone="muted">Open a terminal and ask where vth is. Paste the line it prints into the field.</Text>
        <Stack gap={1}>
          <Text weight="medium">Linux and macOS</Text>
          <Code label="Command that finds vth on Linux and macOS">which vth</Code>
        </Stack>
        <Stack gap={1}>
          <Text weight="medium">Windows</Text>
          <Code label="Command that finds vth on Windows">where vth</Code>
        </Stack>
        <Text size="sm" tone="muted">
          Nothing leaves this PC. The app runs the program you choose with a fixed list of commands, and keeps no other
          setting here.
        </Text>
      </Stack>
    </Card>
  );
}

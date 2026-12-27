import type { BotTemplateInfo } from "../../api/types";
import type { AvatarArt } from "../../design/contract/agents";
import type { ScreenState } from "../../design/contract/common";
import { own } from "../../design/i18n";
import { Avatar, Button, Dialog, Dot, GroupList, Grid, Notice, PaneHint, ProgressBar, RoleCard, Section, Skeleton, Stack, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import { hiredCount, type Hire } from "./team";

// Build your team (Spec 16 section 18.21): the roles that can be hired as cards, all of them at once or the picked ones, and
// the sheet that hires them one after the other and names each one that failed.

export interface TeamRoles {
  open: readonly BotTemplateInfo[];
  /** The ones the computer cannot give yet, each with its reason. */
  closed: readonly BotTemplateInfo[];
}

export interface TeamUi {
  /** null: the cards are not being picked. */
  picked: readonly string[] | null;
  /** The sheet of the hiring: what it asks for, and how far it is. */
  hire: { plan: readonly Hire[]; phase: "ask" | "hiring" | "ended" } | null;
}

export const initialTeamUi: TeamUi = { picked: null, hire: null };

export interface TeamHandlers {
  onRetry: () => void;
  /** Pick the roles, or stop picking them. */
  onPicking: (on: boolean) => void;
  onPick: (id: string) => void;
  /** Opens the question for these roles. */
  onAsk: (ids: readonly string[]) => void;
  /** Hires the ones that are not hired yet. */
  onHire: () => unknown;
  onClose: () => void;
  onBlank: () => void;
}

export interface TeamViewProps {
  state: ScreenState<TeamRoles>;
  /** The roles the sheet is about. */
  asked: readonly BotTemplateInfo[];
  ui: TeamUi;
  handlers: TeamHandlers;
}

/** The picture of a role before it is an agent. */
export const artOf = (role: Pick<BotTemplateInfo, "avatar" | "name">): AvatarArt => ({ style: role.avatar.style, tint: role.avatar.tint, seed: role.name });

const HIRE_WORD: Record<Hire["state"], { tone: "muted" | "info" | "success" | "danger" | "warning"; word: string }> = {
  waiting: { tone: "muted", word: "Not asked yet" },
  hiring: { tone: "info", word: "Hiring" },
  hired: { tone: "success", word: "Hired" },
  refused: { tone: "danger", word: "Failed" },
  open: { tone: "warning", word: "Not confirmed" },
};

function HireSheet({ hire, roles, handlers }: { hire: NonNullable<TeamUi["hire"]>; roles: readonly BotTemplateInfo[]; handlers: TeamHandlers }) {
  const { plan, phase } = hire;
  const hired = hiredCount(plan);
  const failed = plan.length - hired;
  const all = phase === "ended" && failed === 0;
  const at = Math.min(plan.length, hired + plan.filter((entry) => entry.state === "refused" || entry.state === "open").length + 1);
  const many = plan.length === 1 ? "Hire 1 agent" : `Hire ${plan.length} agents`;
  return (
    <Dialog
      title={phase === "ask" ? many : phase === "hiring" ? "Hiring the team" : all ? "Team hired" : "Not everyone was hired"}
      icon={all ? "check" : "bot"}
      onClose={handlers.onClose}
      dismissible={phase !== "hiring"}
      actions={
        phase === "hiring" ? (
          <Button label="Hiring" busy disabled onPress={() => undefined} />
        ) : all ? (
          <Button label="Open the team" onPress={handlers.onClose} />
        ) : (
          <>
            <Button variant="ghost" label={phase === "ask" ? "Cancel" : hired > 0 ? "Keep the hired" : "Close"} onPress={handlers.onClose} />
            <Button label={phase === "ask" ? many : "Try again"} icon={phase === "ask" ? "plus" : "refresh"} onPress={handlers.onHire} />
          </>
        )
      }
    >
      <Stack gap={3}>
        {phase === "ask" ? <Text tone="muted">{`${plural(plan.length, "agent")} will join your team, one after the other. You can change them later.`}</Text> : null}
        {phase === "hiring" ? (
          <Stack gap={2}>
            <Text announce>{`Hiring ${at} of ${plan.length}`}</Text>
            <ProgressBar label="Hiring" value={hired / plan.length} />
          </Stack>
        ) : null}
        {all ? <Text announce>{`Hired ${hired}. They are in the Agents list.`}</Text> : null}
        {phase === "ended" && !all ? (
          <Notice tone={hired > 0 ? "warning" : "danger"} title={hired > 0 ? `Hired ${hired}, ${failed} failed` : "No agent could be hired"}>
            Try again asks only for the ones that are not hired.
          </Notice>
        ) : null}
        <GroupList
          label="Roles to hire"
          rows={plan.map((entry) => {
            const role = roles.find((one) => one.id === entry.template);
            const { tone, word } = HIRE_WORD[entry.state];
            return {
              id: entry.template,
              lead: <Avatar name={entry.name} art={role ? artOf(role) : null} />,
              title: own(entry.name),
              second: phase === "ask" ? role && own(role.description) : <Dot tone={tone} label={word} />,
              meta: entry.text ?? undefined,
              wrap: true,
            };
          })}
        />
      </Stack>
    </Dialog>
  );
}

function Cards({ roles, ui, onPick }: { roles: readonly BotTemplateInfo[]; ui: TeamUi; onPick: (id: string) => void }) {
  return (
    <Grid min={280} gap={3}>
      {roles.map((role) => (
        <RoleCard
          key={role.id}
          name={role.name}
          job={role.description}
          department={role.department}
          head={role.head}
          art={artOf(role)}
          harness={role.harness}
          model={role.model}
          skills={role.skills}
          closed={role.available ? null : (role.reason ?? "The computer cannot give this role yet.")}
          picked={ui.picked?.includes(role.id)}
          onPick={() => onPick(role.id)}
        />
      ))}
    </Grid>
  );
}

export function TeamView({ state, asked, ui, handlers }: TeamViewProps) {
  const { data } = state;
  const open = data?.open ?? [];
  const picked = ui.picked ?? [];
  return (
    <Stack gap={4}>
      <Text tone="muted">Each agent has a job and starts with its own skills. Hire them all, or pick the ones you want. You can change anything later.</Text>
      {state.status === "loading" ? (
        <Skeleton label="Loading the roles" shape="cards" rows={4} slow={state.slow} />
      ) : data === null ? (
        <Notice tone="danger" title="The roles did not load" action={{ label: "Try again", onPress: handlers.onRetry }}>
          {state.error?.message ?? "The computer did not answer."}
        </Notice>
      ) : (
        <>
          {open.length === 0 ? (
            <PaneHint icon="check" title="Your team is complete">
              Every role that can be hired is on your team.
            </PaneHint>
          ) : (
            <Stack direction="row" gap={2} align="center" wrap>
              {ui.picked === null ? (
                <Button label="Hire the whole team" icon="plus" onPress={() => handlers.onAsk(open.map((role) => role.id))} />
              ) : (
                <Button label={`Hire ${picked.length}`} icon="plus" disabled={picked.length === 0} onPress={() => handlers.onAsk(picked)} />
              )}
              <Button label="Pick one" variant="secondary" pressed={ui.picked !== null} onPress={() => handlers.onPicking(ui.picked === null)} />
            </Stack>
          )}
          <Button label="Start with a blank agent" variant="link" onPress={handlers.onBlank} />
          {open.length > 0 ? <Cards roles={open} ui={ui} onPick={handlers.onPick} /> : null}
          {data.closed.length > 0 ? (
            <Section label="Not available yet" count={data.closed.length}>
              <Cards roles={data.closed} ui={initialTeamUi} onPick={() => undefined} />
            </Section>
          ) : null}
        </>
      )}
      {ui.hire ? <HireSheet hire={ui.hire} roles={asked} handlers={handlers} /> : null}
    </Stack>
  );
}

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useEffectEvent, useMemo, useReducer, useState, type ComponentType } from "react";
import { chatSessionNew } from "../../api/chat";
import type { AgentTemplate, TemplatesView } from "../../design/contract/agentTemplates";
import type { ScreenState } from "../../design/contract/common";
import type { ProviderInfo } from "../../design/contract/providers";
import { Notice, Text, base64Of, useDevice, type SessionHarness } from "../../design/primitives";
import { availabilityOf, availabilityText, canAnswer, harnessNameIn, missingAmong, missingOf, providerRows, type HarnessRow } from "../chat/providers";
import { homeRenewed } from "../../components/dock/homeRenewed";
import { useHarnessRows } from "../chat/useSlash";
import { formatDate } from "../shared/format";
import { toErrorView, useResource } from "../shared/resource";
import { AgentsView } from "./AgentsView";
import { AppAgentsView, type AppAgentsViewProps } from "./AppAgentsView";
import { agentsClient, modelIdOf, type AgentsClient } from "./agentsClient";
import { hiredTemplates, templateOf, writtenTint, type AgentsData } from "./agentsData";
import { agentsReducer, createReducer, emptyCreate, initialAgentsUi, nameProblem, teamSize, type CreateForm } from "./agents";
import { botsChanged } from "./changed";
import type { BotsManage } from "./manage";
import { filterTemplates, hireable, initialTeamUi, teamReducer } from "./team";

// The container of the Agents list (UX11-34): loads the agents, the templates and the harnesses of this PC, and runs New
// agent (with its picture), Hire (one `bots create --template` after the other, with Try again for the ones that failed),
// New session, Renew Home and Turn on or off. Delete and the departments are the page's dialogs (`manage`).

export interface AgentsProps {
  now: () => string;
  navigate: (address: string) => void;
  /** `/agents?new=1`: the form opens once the list has loaded. */
  askNew?: boolean | undefined;
  onNewClosed?: (() => void) | undefined;
  manage?: BotsManage | undefined;
  /** Raised by the page after a delete or a department change: the list is read again. */
  version?: number | undefined;
  refreshMs?: number | undefined;
  client?: AgentsClient | undefined;
  /** The agent whose page is open beside the list (a tablet). */
  active?: string | undefined;
}

export const agentAddress = (id: string, query = ""): string => `/agents/${encodeURIComponent(id)}${query}`;

/** The harness rows as providers of the selects, the ready ones first: ready only when a chat can be sent with it now. */
export function providerRowsOf(rows: readonly HarnessRow[]): ProviderInfo[] {
  return providerRows(rows).map((row) => {
    const availability = availabilityOf(row);
    return {
      id: row.name,
      name: row.display_name || row.name,
      state: availability === "ready" ? "ready" : availability === "needs-login" ? "needs-login" : "not-installed",
      hint: availability === "ready" ? null : (row.hint ?? availabilityText(row)),
      models: (row.models ?? []).map((model) => ({ id: model.id, name: model.name, isDefault: model.is_default })),
      efforts: row.efforts ?? [],
    };
  });
}

/** The harness rows of New session and of the agent's harness menu, in the same order; one that cannot answer says why. */
export const sessionRowsOf = (rows: readonly HarnessRow[]): SessionHarness[] =>
  providerRows(rows).map((row) => ({ id: row.name, name: row.display_name || row.name, ready: canAnswer(row), reason: canAnswer(row) ? null : availabilityText(row) }));

export function Agents({ now, navigate, askNew, onNewClosed, manage, version = 0, refreshMs, client = agentsClient, active }: AgentsProps) {
  const app = useDevice().platform === "app";
  const queryClient = useQueryClient();
  const list = useResource<AgentsData>((signal) => client.list(signal), { now, isEmpty: (view) => teamSize(view) === 0, ...(refreshMs === undefined ? {} : { refreshMs }) });
  const templates = useResource((signal) => client.templates(signal), { now });
  const rows = useHarnessRows();
  const [ui, dispatch] = useReducer(agentsReducer, initialAgentsUi);
  const [team, dispatchTeam] = useReducer(teamReducer, initialTeamUi);
  const [form, setForm] = useState<CreateForm | null>(null);
  const [note, setNote] = useState<{ tone: "success" | "danger"; text: string; detail?: string | undefined } | null>(null);
  const [turning, setTurning] = useState<string[]>([]);
  const data = list.state.data;

  const reread = useEffectEvent(list.refresh);
  useEffect(() => {
    if (version > 0) {
      reread();
    }
  }, [version]);
  const loaded = data !== null;
  const openAsked = useEffectEvent(() => setForm(emptyCreate("template")));
  useEffect(() => {
    if (askNew && loaded) {
      openAsked();
    }
  }, [askNew, loaded]);

  const changed = () => {
    botsChanged(queryClient);
    list.refresh();
  };
  const update = (action: Parameters<typeof createReducer>[1]) => setForm((was) => (was ? createReducer(was, action) : was));
  const closeNew = () => {
    setForm(null);
    if (askNew) {
      onNewClosed?.();
    }
  };

  const hired = hiredTemplates(data);
  const catalog: AgentTemplate[] = useMemo(() => (templates.state.data ?? []).map((row) => templateOf(row, harnessNameIn(rows))), [templates.state.data, rows]);
  const open = catalog.filter((entry) => !hired.has(entry.id) || !entry.available);
  const view: TemplatesView = { items: open, total: open.length };
  const templateState: ScreenState<TemplatesView> = { ...templates.state, data: templates.state.data ? filterTemplates(view, team.query) : null };
  const createState: ScreenState<TemplatesView> = { ...templates.state, data: templates.state.data ? { items: catalog, total: catalog.length } : null };
  const rowOf = (id: string) => templates.state.data?.find((entry) => entry.id === id);

  const taken = data?.items.map((agent) => agent.name) ?? [];
  const create = () => {
    if (!form) {
      return;
    }
    if (nameProblem(form.name, taken) !== null) {
      update({ type: "try" });
      return;
    }
    update({ type: "creating" });
    const made = form.template ? rowOf(form.template) : undefined;
    const model = made && made.harness === form.harness ? modelIdOf(rows, form.harness, made.model ?? null) : null;
    const { art, picture } = form;
    client
      .create({ name: form.name.trim(), description: form.description, harness: form.harness, model, template: form.template })
      .then(async (bot) => {
        // The agent is made: a refused picture is said on its page, and the agent stays.
        const mark = picture ? { png: base64Of(picture) } : { style: art.style, tint: writtenTint({ ...art, seed: bot.name }, made?.avatar ?? null), custom: art.custom };
        const avatar = await client.setAvatar(bot.id, mark).then(
          () => "",
          () => "&avatar=refused",
        );
        setForm(null);
        if (askNew) {
          onNewClosed?.();
        }
        changed();
        navigate(agentAddress(bot.id, `?created=1${avatar}`));
      })
      .catch((error: unknown) => update({ type: "failed", message: toErrorView(error).message }));
  };

  const hire = (ids: string[], earlier: number, all: number) => {
    dispatchTeam({ type: "hiring", done: all - ids.length, total: all });
    const slow = setTimeout(() => dispatchTeam({ type: "slow" }), 2000);
    const run = async () => {
      const failed: string[] = [];
      let message: string | null = null;
      for (const [at, id] of ids.entries()) {
        const template = rowOf(id);
        const harness = template?.harness ?? null;
        try {
          await client.create({ name: "", description: "", harness, model: modelIdOf(rows, harness, template?.model ?? null), template: id });
        } catch (error) {
          failed.push(id);
          message = toErrorView(error).message;
        }
        dispatchTeam({ type: "hiring", done: all - ids.length + at + 1, total: all });
      }
      return { failed, message };
    };
    void run().then(({ failed, message }) => {
      clearTimeout(slow);
      dispatchTeam({ type: "result", hired: earlier + ids.length - failed.length, failed, total: all, message });
      changed();
    });
  };
  const startHire = (ids: string[]) => dispatchTeam({ type: "confirm", ids });

  const turn = (ids: string[], on: boolean) => {
    const agents = (data?.items ?? []).filter((agent) => ids.includes(agent.id) && agent.enabled !== on && agent.kind === "bot");
    dispatch({ type: "clearSelection" });
    if (agents.length === 0) {
      return;
    }
    setTurning(agents.map((agent) => agent.id));
    void Promise.allSettled(agents.map((agent) => client.setEnabled(agent.id, on))).then((results) => {
      setTurning([]);
      const refused = results.flatMap((result) => (result.status === "rejected" ? [toErrorView(result.reason).message] : []));
      setNote(refused.length > 0 ? { tone: "danger", text: refused[0] ?? "" } : null);
      changed();
    });
  };

  const startSession = (id: string, harness: string) => {
    dispatch({ type: "sessionFor", id: null });
    chatSessionNew({ bot: id, harness }).then(
      (session) => navigate(`/chat?session=${encodeURIComponent(session.id)}`),
      (error: unknown) => setNote({ tone: "danger", text: toErrorView(error).message }),
    );
  };
  const renew = () => {
    const target = ui.renew;
    if (!target) {
      return;
    }
    dispatch({ type: "renewing" });
    client.renewHome(target.id).then(
      () => {
        homeRenewed(target.id);
        dispatch({ type: "closeRenew" });
        const name = data?.items.find((agent) => agent.id === target.id)?.name ?? target.id;
        setNote({ tone: "success", text: "Home renewed", detail: `${name} starts fresh. The old Home is kept as "Home until ${formatDate(now())}".` });
        changed();
      },
      (error: unknown) => dispatch({ type: "renewFailed", message: toErrorView(error).message }),
    );
  };

  const providers = providerRowsOf(rows);
  const sessionRows = sessionRowsOf(rows);
  const notReady = rows.filter((row) => !canAnswer(row)).map((row) => row.name);
  const hireUi = team.hire;
  // The ones still to come: a retry hires the ones that failed.
  const batch = hireUi && hireUi.failed.length > 0 ? hireUi.failed : (hireUi?.ids ?? []);
  const hiring = hireUi?.phase === "hiring" ? batch.slice(Math.max(0, hireUi.done - (hireUi.ids.length - batch.length))) : [];

  // The PC has the dense table; below 1024 px the list is cards.
  const View: ComponentType<AppAgentsViewProps> = app ? AppAgentsView : AgentsView;
  return (
    <View
      active={active}
      state={list.state}
      harnessName={harnessNameIn(rows)}
      ui={ui}
      until={formatDate(now())}
      manage={manage}
      turning={turning}
      note={
        <>
          {note ? (
            <Notice tone={note.tone} title={note.tone === "danger" ? "That did not work" : note.text} action={{ label: "Dismiss", onPress: () => setNote(null), variant: "secondary" }}>
              {note.tone === "danger" ? note.text : note.detail}
            </Notice>
          ) : null}
          {data && data.items.some((agent) => agent.status === "replying") ? <Text tone="muted" announce>{`${data.items.filter((agent) => agent.status === "replying").map((agent) => agent.name).join(", ")} replying now.`}</Text> : null}
        </>
      }
      handlers={{
        onRetry: list.retry,
        onQuery: (value) => dispatch({ type: "query", value }),
        onSort: (key) => dispatch({ type: "sort", key }),
        onStatus: (values) => dispatch({ type: "status", values }),
        onHarness: (values) => dispatch({ type: "harness", values }),
        onHideOff: (on) => dispatch({ type: "hideOff", on }),
        onHidePaused: (on) => dispatch({ type: "hidePaused", on }),
        onGroup: (on) => dispatch({ type: "group", on }),
        onToggle: (id) => dispatch({ type: "toggle", id }),
        onToggleAll: (ids, on) => dispatch({ type: "toggleAll", ids, on }),
        onClearSelection: () => dispatch({ type: "clearSelection" }),
        onMore: () => dispatch({ type: "more" }),
        onClearFilters: () => dispatch({ type: "clearFilters" }),
        onOpen: (id) => navigate(agentAddress(id)),
        onNew: () => setForm(emptyCreate("template")),
        onTeam: () => dispatch({ type: "team", on: !ui.team }),
        onNewSession: (id) => dispatch({ type: "sessionFor", id }),
        onEdit: (id) => navigate(agentAddress(id, "?tab=settings")),
        onTurn: turn,
        onCloseSession: () => dispatch({ type: "sessionFor", id: null }),
        onConfirmRenew: renew,
        onCloseRenew: () => dispatch({ type: "closeRenew" }),
      }}
      session={{ harnesses: sessionRows, onRenew: (id) => dispatch({ type: "askRenew", id }), onNew: startSession }}
      team={{
        state: templateState,
        ui: team,
        hiring,
        handlers: {
          onQuery: (value) => dispatchTeam({ type: "query", value }),
          onPick: (on) => dispatchTeam({ type: "pick", on }),
          onToggle: (id) => dispatchTeam({ type: "toggle", id }),
          onHireAll: () => startHire(hireable(open).map((entry) => entry.id)),
          onHirePicked: () => startHire(team.picked),
          onBlank: () => setForm({ ...emptyCreate("form"), source: "blank" }),
          onRetry: templates.retry,
        },
        hire: hireUi
          ? {
              hire: hireUi,
              templates: catalog,
              notReady,
              missing: rows.flatMap((row) => missingOf(row) ?? []),
              onNavigate: navigate,
              onConfirm: () => hire(hireUi.ids, 0, hireUi.ids.length),
              onRetry: () => hire(hireUi.failed, hireUi.hired, hireUi.ids.length),
              onClose: () => dispatchTeam({ type: "close" }),
              onDone: () => {
                dispatchTeam({ type: "close" });
                dispatchTeam({ type: "pick", on: false });
                dispatch({ type: "team", on: false });
              },
            }
          : null,
      }}
      create={
        form
          ? {
              form,
              templates: createState,
              providers,
              missing: missingAmong(rows, form.harness),
              onNavigate: navigate,
              taken,
              handlers: {
                onSource: (value) => update({ type: "source", value }),
                onQuery: (value) => update({ type: "query", value }),
                onTemplate: (entry) => update({ type: "template", id: entry.id, name: entry.name, description: entry.job, harness: rowOf(entry.id)?.harness ?? null, art: entry.avatar }),
                onBlank: () => update({ type: "blank" }),
                onBack: () => update({ type: "back" }),
                onName: (value) => update({ type: "name", value }),
                onDescription: (value) => update({ type: "description", value }),
                onHarness: (value) => update({ type: "harness", value }),
                onAvatar: (value) => update({ type: "art", art: value.art, picture: value.picture }),
                onCreate: create,
                onClose: closeNew,
              },
            }
          : null
      }
    />
  );
}

import { useEffect, useEffectEvent, useReducer, useState } from "react";
import type { BotsApi } from "../../design/contract/bots";
import { useDevice } from "../../design/primitives";
import { toErrorView, useResource } from "../shared/resource";
import { Agents } from "./Agents";
import { BotsView } from "./BotsView";
import type { BotsManage } from "./manage";
import { botsReducer, initialBotsUi, inputOf, type BotChange } from "./bots";

// The container of S-21: loads the bots, applies the conversations that are added while the page is open,
// and runs the New bot flow. It gets the API and the clock as props, so it never imports a mock.

export interface BotsProps {
  api: BotsApi;
  now: () => string;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  compact?: boolean | undefined;
  /** The id of the open bot, when this is a tablet's list pane. */
  active?: string | undefined;
  /** Open the New bot form once the list has loaded. */
  askNew?: boolean | undefined;
  /** The form asked for that way was closed. */
  onNewClosed?: (() => void) | undefined;
  /** The phone and tablet's add button; the sheet it opens is the caller's. */
  onNewChat?: (() => void) | undefined;
  /** The PC's menus to delete a bot and to make, edit and remove a department. */
  manage?: BotsManage | undefined;
  /** Raised by the caller after it changed a bot or a department: the list is read again. */
  version?: number | undefined;
  /** How often the list is read again while it is open, with no mark: the PC pushes no event. */
  refreshMs?: number | undefined;
}

export function botAddress(id: string): string {
  return `/agents/${encodeURIComponent(id)}`;
}

/** The PC draws the Agents table (UX11-34); the phone and the tablet keep their own list. */
export function Bots(props: BotsProps) {
  const { platform } = useDevice();
  if (platform === "pc" && !props.compact) {
    return <Agents now={props.now} navigate={props.navigate} askNew={props.askNew} onNewClosed={props.onNewClosed} manage={props.manage} version={props.version} refreshMs={props.refreshMs} />;
  }
  return <AppList {...props} />;
}

function AppList({ api, now, navigate, compact, active, askNew, onNewClosed, onNewChat, refreshMs, manage, version = 0 }: BotsProps) {
  const list = useResource((signal) => api.list(signal), {
    now,
    isEmpty: (view) => view.items.every((bot) => bot.kind === "father"),
    ...(refreshMs === undefined ? {} : { refreshMs }),
  });
  const { patch, refresh } = list;
  const reread = useEffectEvent(refresh);
  useEffect(() => {
    if (version > 0) {
      reread();
    }
  }, [version]);
  const [ui, dispatch] = useReducer(botsReducer, initialBotsUi);
  const [changes, setChanges] = useState<BotChange[]>([]);
  const data = list.state.data;

  const onEvent = useEffectEvent((event: Parameters<Parameters<BotsApi["subscribe"]>[0]>[0]) => {
    const name = data?.items.find((bot) => bot.id === event.id)?.name ?? event.id;
    const { id, title, updated_at } = event.session;
    patch((view) => ({ ...view, items: view.items.map((bot) => (bot.id === event.id ? { ...bot, latest_session: { id, title, updated_at } } : bot)) }));
    setChanges((earlier) => [...earlier, { id: event.id, name, title, at: updated_at }]);
  });
  useEffect(() => api.subscribe(onEvent), [api]);

  const openNew = () => {
    dispatch({ type: "openNew", departments: data?.departments ?? [] });
    Promise.all([api.templates(), api.harnesses()]).then(
      ([templates, harnesses]) => dispatch({ type: "templates", templates, harnesses }),
      (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
    );
  };

  const loaded = data !== null;
  const openAsked = useEffectEvent(openNew);
  useEffect(() => {
    if (askNew && loaded) {
      openAsked();
    }
  }, [askNew, loaded]);

  const create = () => {
    if (!ui.form) {
      return;
    }
    const result = inputOf(ui.form);
    if ("problems" in result) {
      dispatch({ type: "refused", error: { code: "USAGE", message: "Check the fields below.", problems: result.problems, retryable: false, command: null } });
      return;
    }
    dispatch({ type: "sending" });
    api.create(result.input).then(
      (item) => {
        patch((view) => ({ ...view, items: [...view.items, item] }));
        dispatch({ type: "closeNew" });
        navigate(`/agents/${encodeURIComponent(item.id)}`);
      },
      (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
    );
  };

  return (
    <BotsView
      state={list.state}
      ui={ui}
      changes={changes}
      compact={compact}
      onNewChat={onNewChat}
      active={active}
      onRetry={list.retry}
      onQuery={(value) => dispatch({ type: "query", value })}
      onMore={() => dispatch({ type: "more" })}
      onOpen={(id) => navigate(botAddress(id))}
      onSchedules={() => navigate("/schedules")}
      onNew={openNew}
      manage={manage}
      dialog={{
        onPick: (template) => dispatch({ type: "pick", template }),
        onMoreChoices: () => dispatch({ type: "more-choices" }),
        onName: (value) => dispatch({ type: "name", value }),
        onDepartment: (value) => dispatch({ type: "department", value }),
        onHarness: (value) => dispatch({ type: "harness", value }),
        onCreate: create,
        onClose: () => {
          dispatch({ type: "closeNew" });
          if (askNew) {
            onNewClosed?.();
          }
        },
      }}
    />
  );
}

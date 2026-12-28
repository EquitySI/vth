import { useEffect, useEffectEvent, useReducer, useRef, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import type { BotFilesView, BotProfile, BotsApi, BotsEvent, MemoryText } from "../../design/contract/bots";
import { base64Of, useDevice, type AvatarValue } from "../../design/primitives";
import type { RunsBoard, SchedulesApi } from "../../design/contract/schedules";
import { chatSessionNew } from "../../api/chat";
import { askInDock } from "../../components/dock/dockAsk";
import { useHarnessRows } from "../chat/useSlash";
import { guard } from "../runs/client";
import { runsAddress, scheduleAddress } from "../schedules/addresses";
import { artOf, harnessIdOf, statusOf } from "../bots/agentsData";
import type { RenewUi } from "../bots/agents";
import { providerRowsOf } from "../bots/Agents";
import { botsChanged } from "../bots/changed";
import { canAnswer, availabilityText } from "../chat/providers";
import { formatDate } from "../shared/format";
import { changesOf as agentChanges, type Draft } from "./agentPage";
import { useAgentPage } from "./useAgentPage";
import type { AgentPcProps } from "./AgentPageView";
import { useQueryClient } from "@tanstack/react-query";
import { useAddressSync } from "../shared/addressSync";
import { toErrorView, useResource } from "../shared/resource";
import { agentChatAddress } from "./agentChat";
import type { BotChange } from "./NewChats";
import { BotDetailView } from "./BotDetailView";
import {
  botAddressOf,
  botDetailReducer,
  botPlaceOf,
  changesOf,
  initialBotDetailUi,
  isNewBot,
  overwriteChanges,
  sessionsOf,
  type BotPlace,
  type SettingsTab,
} from "./botDetail";

// The container of S-22: loads the bot (and, on the PC, its profile), the open memory file and the open folder,
// applies the chats that are added while the page is open, and runs the settings popup's Save, Reload and
// Overwrite. On the PC it also runs the page of UX11-35: the Settings form's Save and Revert, Renew Home, the avatar,
// the harness menu, Turn off or on and Delete. It gets the API and the clock as props, so it never imports a mock.

const NO_RUNS: RunsBoard = { range: "7d", from: "", to: "", now: "", schedules: [], runs: [], upcoming: [], more: false, bots: [] };

export interface BotDetailProps {
  api: BotsApi;
  /** The runs of the bot's schedules come from the schedules. */
  schedules: SchedulesApi;
  now: () => string;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  id: string;
  /** A phone's way back to the list. */
  onBack?: (() => void) | undefined;
  /** The tab, file and folder the address asks for; a change made here is written back through `navigate`. */
  place?: BotPlace | undefined;
  /** `bots enable` and `bots disable` (Spec 31 section 7.3): the design says to use a terminal; the page does it. */
  onEnable: (id: string, enabled: boolean) => Promise<unknown>;
  /** How often the bot is read again while its page is open, with no mark: the PC pushes no event. */
  refreshMs?: number | undefined;
  /** The chat of the agent with this session open (null: its Home), for the Sessions tab. Its addresses go to `navigate`. */
  renderChat?: ((session: string | null, navigate: (address: string) => void) => ReactNode) | undefined;
}

export function BotDetail({ api, schedules, now, navigate, id, onBack, place, onEnable, refreshMs, renderChat }: BotDetailProps) {
  const { platform } = useDevice();
  const pc = platform === "pc";
  const [ui, dispatch] = useReducer(botDetailReducer, undefined, () => ({ ...initialBotDetailUi, ...place }));
  useAddressSync(botAddressOf(id, ui), place ? botAddressOf(id, place) : undefined, navigate, (address) => {
    const next = botPlaceOf(new URLSearchParams(address.split("?")[1]));
    dispatch({ type: "place", place: next });
  });
  const show = useResource((signal) => api.show(id, signal), { now, isEmpty: isNewBot, ...(refreshMs === undefined ? {} : { refreshMs }) });
  // The profile is the PC's: the app never asks for it.
  const profile = useResource<BotProfile | null>((signal) => (pc ? api.profile(id, signal) : Promise.resolve(null)), { now });
  const view = show.state.data;
  // The PC's runs card loads its own (Spec 16 section 18.22); the app's list reads them here.
  const runs = useResource<RunsBoard>((signal) => (pc ? Promise.resolve(NO_RUNS) : schedules.board("7d", id, null, signal)), { now });
  const openMemory = pc && ui.tab === "memory" ? (ui.memoryFile ?? view?.memory[0]?.name ?? null) : null;
  const memory = useResource<MemoryText | null>((signal) => (openMemory === null ? Promise.resolve(null) : api.memoryShow(id, openMemory, signal)), { now });
  const folder = pc && ui.tab === "files" ? ui.folder : null;
  const files = useResource<BotFilesView | null>((signal) => (folder === null ? Promise.resolve(null) : api.files(id, folder, signal)), { now });
  const [changes, setChanges] = useState<BotChange[]>([]);
  const [enableFailed, setEnableFailed] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<{ what: "session" | "harness"; message: string } | null>(null);
  // The providers of New session and of Settings' Harness card: the PC's only (the app has neither).
  const rows = useHarnessRows(pc);
  const { patch } = show;
  const page = useAgentPage(id, schedules, now, pc, refreshMs);
  const queryClient = useQueryClient();
  // `/agents/<id>?created=1` (and `&avatar=refused`): the agent was just made from the list. The address says only that
  // the picture was refused, never in words a link could choose.
  const location = useLocation();
  const [arrival, setArrival] = useState(() => {
    const query = new URLSearchParams(location.search);
    return { created: query.get("created") === "1", avatar: query.get("avatar") === "refused" };
  });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveRefusal, setSaveRefusal] = useState<string | null>(null);
  const [renew, setRenew] = useState<RenewUi | null>(null);
  const [deleting, setDeleting] = useState(false);

  // A memory file or a folder was picked: ask for it, keeping what is shown until it arrives.
  const memoryKey = useRef(openMemory);
  useEffect(() => {
    if (memoryKey.current !== openMemory) {
      memoryKey.current = openMemory;
      memory.refresh();
    }
  }, [openMemory, memory]);
  const folderKey = useRef(folder);
  useEffect(() => {
    if (folderKey.current !== folder) {
      folderKey.current = folder;
      files.refresh();
    }
  }, [folder, files]);

  const onEvent = useEffectEvent((event: BotsEvent) => {
    if (event.id === id) {
      patch((data) => ({ ...data, sessions: [event.session, ...data.sessions.filter((session) => session.id !== event.session.id)] }));
    }
  });
  useEffect(() => api.subscribe(onEvent), [api]);

  // A chat that somebody else added while the page is open is named once: an event brings it, or the next read does.
  const known = useRef<Set<string> | null>(null);
  const sessions = view?.sessions;
  const name = view?.bot.name ?? id;
  useEffect(() => {
    if (!sessions) {
      return;
    }
    const earlier = known.current;
    known.current = new Set([...(earlier ?? []), ...sessions.map((session) => session.id)]);
    const added = earlier === null ? [] : sessions.filter((session) => !earlier.has(session.id));
    if (added.length > 0) {
      setChanges((all) => [...all, ...added.map((session) => ({ name, title: session.title, at: `${session.id} ${session.updated_at}` }))]);
    }
  }, [sessions, name]);
  const openSession = (session: string) => {
    known.current?.add(session);
    navigate(agentChatAddress(`/chat?session=${encodeURIComponent(session)}`, id));
  };

  const openSettings = (tab?: SettingsTab) => {
    if (!view || !profile.state.data) {
      return;
    }
    dispatch({ type: "openSettings", bot: view.bot, profile: profile.state.data, ...(tab ? { tab } : {}) });
    api.harnesses().then(
      (harnesses) => dispatch({ type: "settings", action: { type: "harnesses", harnesses } }),
      () => undefined,
    );
  };

  // One write at a time: a second press while the first is on its way writes nothing (the button is busy as well).
  const writing = useRef(false);
  const write = (changesToSend: NonNullable<ReturnType<typeof changesOf>>, close: boolean): Promise<void> => {
    if (writing.current) {
      return Promise.resolve();
    }
    writing.current = true;
    dispatch({ type: "settings", action: { type: "sending" } });
    return api.saveProfile(id, changesToSend).then(
      (result) => {
        dispatch({ type: "settings", action: { type: "saved", result } });
        show.refresh();
        api.profile(id).then(
          (fresh) => {
            profile.patch(() => fresh);
            dispatch({ type: "settings", action: { type: "rebase", names: result.saved, profile: fresh } });
          },
          () => undefined,
        );
        if (close && result.conflicts.length === 0) {
          dispatch({ type: "closeSettings" });
        }
      },
      (error: unknown) => dispatch({ type: "settings", action: { type: "refused", message: toErrorView(error).message } }),
    ).finally(() => {
      writing.current = false;
    });
  };

  const enable = (enabled: boolean) =>
    onEnable(id, enabled).then(
      () => show.refresh(),
      (error: unknown) => {
        setEnableFailed(toErrorView(error).message);
      },
    );

  const settings = ui.settings;
  const home = view ? sessionsOf(view.sessions).find((session) => session.home) : undefined;

  const newSession = (harness: string) => {
    setRefusal(null);
    return guard(() => chatSessionNew({ bot: id, harness }), "chat sessions new").then(
      (session) => {
        openSession(session.id);
        show.refresh();
      },
      (error: unknown) => setRefusal({ what: "session", message: toErrorView(error).message }),
    );
  };
  const useHarness = (harness: string) => {
    setRefusal(null);
    // Another harness has its own models: the model the agent had is cleared with it.
    return api.saveProfile(id, { general: { harness, model: null } }).then(
      () => {
        show.refresh();
        profile.refresh();
      },
      (error: unknown) => setRefusal({ what: "harness", message: toErrorView(error).message }),
    );
  };

  const bot = view?.bot;
  const agent: AgentPcProps | undefined =
    pc && bot
      ? {
          page,
          status: statusOf({ enabled: bot.enabled, replying: page.extras?.bot?.replying ?? false, paused: page.extras?.bot?.paused ?? false }),
          avatar: { art: artOf(bot.name, page.extras?.face ?? null), picture: page.extras?.face?.src ?? null } satisfies AvatarValue,
          harnesses: rows.flatMap((row) => {
            const harness = harnessIdOf(row.name);
            return harness ? [{ id: harness, name: row.display_name || row.name, ready: canAnswer(row), reason: canAnswer(row) ? null : availabilityText(row) }] : [];
          }),
          providers: providerRowsOf(rows),
          draft,
          saving,
          saved,
          refusal: saveRefusal,
          onDraft: (change) => {
            setSaved(false);
            setDraft((earlier) => ({ ...(earlier ?? { name: bot.name, description: bot.description, harness: bot.harness.name, model: bot.harness.model, effort: bot.harness.reasoning }), ...change }));
          },
          onSave: () => {
            if (!draft || saving) {
              return;
            }
            setSaving(true);
            setSaveRefusal(null);
            api.saveProfile(id, agentChanges(bot, draft)).then(
              () => {
                setSaving(false);
                setSaved(true);
                setDraft(null);
                show.refresh();
                profile.refresh();
                page.refreshExtras();
              },
              (error: unknown) => {
                setSaving(false);
                setSaveRefusal(toErrorView(error).message);
              },
            );
          },
          onRevert: () => {
            setDraft(null);
            setSaved(false);
            setSaveRefusal(null);
          },
          renew,
          until: formatDate(now()),
          onAskRenew: () => setRenew({ id, phase: "confirm", message: null }),
          onConfirmRenew: () => {
            setRenew({ id, phase: "renewing", message: null });
            page.renewHome().then(
              () => {
                setRenew(null);
                page.setNotice("Home renewed");
                show.refresh();
              },
              (error: unknown) => setRenew({ id, phase: "failed", message: toErrorView(error).message }),
            );
          },
          onCloseRenew: () => setRenew(null),
          deleting,
          onAskDelete: () => setDeleting(true),
          onCloseDelete: () => setDeleting(false),
          onDeleted: () => {
            setDeleting(false);
            botsChanged(queryClient);
            navigate("/agents");
          },
          created: arrival.created,
          avatarProblem: arrival.avatar,
          onDismissCreated: () => setArrival({ created: false, avatar: false }),
          onAvatar: (value) => page.setAvatar(value.picture ? { png: base64Of(value.picture) } : { style: value.art.style, tint: value.art.tint ?? null }),
          onHarness: (harness) => void useHarness(harness),
          onNewSession: (harness) => void newSession(harness),
          onChat: () => navigate(`/chat?${home ? "session" : "bot"}=${encodeURIComponent(home ? home.id : id)}`),
          onOpenSession: openSession,
          onOpenSchedule: (schedule) => navigate(scheduleAddress(id, schedule)),
          onAllSchedules: () => navigate("/schedules"),
          onTurn: (on) => void enable(on).then(() => page.refreshExtras()),
        }
      : undefined;
  return (
    <BotDetailView
      schedules={schedules}
      now={now}
      state={show.state}
      profile={profile.state}
      memory={memory.state}
      files={files.state}
      ui={ui}
      changes={changes}
      onBack={onBack}
      onRetry={show.retry}
      onBots={() => navigate("/agents")}
      onRetryProfile={profile.retry}
      onRetryMemory={memory.retry}
      onRetryFiles={files.retry}
      enableFailed={enableFailed}
      onEnable={enable}
      onChat={() => navigate(`/chat?${home ? "session" : "bot"}=${encodeURIComponent(home ? home.id : id)}`)}
      onOpenSession={pc ? openSession : (sessionId) => navigate(`/chat?session=${encodeURIComponent(sessionId)}`)}
      runs={runs.state}
      onRetryRuns={runs.retry}
      onAllRuns={() => navigate(runsAddress({ range: "7d", bot: id, state: "all" }))}
      onTab={(tab) => dispatch({ type: "tab", tab })}
      onMore={(listing) => dispatch({ type: "more", listing })}
      onOpenMemory={(file) => dispatch({ type: "memory", file })}
      onOpenFolder={(path) => dispatch({ type: "folder", path })}
      onSettings={(tab) => openSettings(tab)}
      settings={{
        onTab: (tab) => dispatch({ type: "settings", action: { type: "tab", tab } }),
        onGeneral: (change) => dispatch({ type: "settings", action: { type: "general", change } }),
        onDraft: (file, text) => dispatch({ type: "settings", action: { type: "draft", file, text } }),
        onSave: () => {
          const changesToSend = settings ? changesOf(settings) : null;
          return changesToSend ? write(changesToSend, true) : undefined;
        },
        onClose: () => dispatch({ type: "closeSettings" }),
        onReload: (file) =>
          api.profile(id).then(
            (fresh) => dispatch({ type: "settings", action: { type: "reloaded", file, loaded: fresh.files[file] } }),
            (error: unknown) => dispatch({ type: "settings", action: { type: "refused", message: toErrorView(error).message } }),
          ),
        onOverwrite: (file) => (settings ? write(overwriteChanges(settings, file), false) : undefined),
      }}
      sessions={ui.tab === "sessions" ? renderChat?.(ui.session, (address) => navigate(agentChatAddress(address, id))) : null}
      refusal={refusal}
      onAskNow={(prompt) => askInDock({ bot: id, draft: prompt })}
      agent={agent}
    />
  );
}

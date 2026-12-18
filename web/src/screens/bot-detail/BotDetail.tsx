import { useEffect, useEffectEvent, useReducer, useRef, useState, type ReactNode } from "react";
import type { BotFilesView, BotProfile, BotsApi, BotsEvent, BotView, MemoryText } from "../../design/contract/bots";
import { useDevice } from "../../design/primitives";
import type { RunsBoard, SchedulesApi } from "../../design/contract/schedules";
import { chatSessionNew } from "../../api/chat";
import { askInDock } from "../../components/dock/dockAsk";
import { useHarnessRows } from "../chat/useSlash";
import { guard } from "../runs/client";
import { runsAddress } from "../schedules/addresses";
import { useAddressSync } from "../shared/addressSync";
import { toErrorView, useResource } from "../shared/resource";
import { BotDetailView, type BotChange } from "./BotDetailView";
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
// Overwrite. It gets the API and the clock as props, so it never imports a mock.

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
  /** The settings dialog of the host, in place of the popup of this screen: the PC's page shares the dock's. It is drawn
   * while it is open; the page reads the bot and its profile again when `onClose` is called. */
  renderSettings?: ((open: { bot: BotView["bot"]; tab: SettingsTab | undefined; onClose: () => void }) => ReactNode) | undefined;
}

export function BotDetail({ api, schedules, now, navigate, id, onBack, place, onEnable, refreshMs, renderSettings }: BotDetailProps) {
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
    if (event.id !== id) {
      return;
    }
    patch((data) => ({
      ...data,
      sessions: [event.session, ...data.sessions.filter((session) => session.id !== event.session.id)],
    }));
    setChanges((earlier) => [...earlier, { name: view?.bot.name ?? id, title: event.session.title, at: event.session.updated_at }]);
  });
  useEffect(() => api.subscribe(onEvent), [api]);

  // The host's dialog, when it has one: null while it is closed, else the tab it opens on.
  const [hosted, setHosted] = useState<{ tab: SettingsTab | undefined } | null>(null);
  const closeHosted = () => {
    setHosted(null);
    show.refresh();
    profile.refresh();
  };

  const openSettings = (tab?: SettingsTab) => {
    if (!view || !profile.state.data) {
      return;
    }
    if (renderSettings) {
      setHosted({ tab });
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
      onOpenSession={(sessionId) => navigate(`/chat?session=${encodeURIComponent(sessionId)}`)}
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
      hosted={renderSettings && hosted && view ? renderSettings({ bot: view.bot, tab: hosted.tab, onClose: closeHosted }) : null}
      rows={rows}
      refusal={refusal}
      onNewSession={(harness) => {
        setRefusal(null);
        return guard(() => chatSessionNew({ bot: id, harness }), "chat sessions new").then(
          (session) => navigate(`/chat?session=${encodeURIComponent(session.id)}`),
          (error: unknown) => setRefusal({ what: "session", message: toErrorView(error).message }),
        );
      }}
      onUseHarness={(harness) => {
        setRefusal(null);
        // Another harness has its own models: the model the agent had is cleared with it.
        return api.saveProfile(id, { general: { harness, model: null } }).then(
          () => {
            show.refresh();
            profile.refresh();
          },
          (error: unknown) => setRefusal({ what: "harness", message: toErrorView(error).message }),
        );
      }}
      onAllSchedules={() => navigate("/agents/schedules")}
      onAskNow={(prompt) => askInDock({ bot: id, draft: prompt })}
    />
  );
}

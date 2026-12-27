import { useEffect, useRef, useState, type ReactNode } from "react";
import * as Application from "expo-application";
import * as Clipboard from "expo-clipboard";
import { argv } from "../../api/argv";
import { read } from "../../api/bots";
import { createChatsApi, type ChatsApi } from "../../api/chats";
import type { Transport } from "../../api/transport";
import { useConnection } from "../../connection/provider";
import type { Computer } from "../../design/contract/computers";
import type { ThisDevice } from "../../design/contract/devices";
import type { VersionInfo } from "../../design/contract/settings";
import { buildDiagnostics } from "../../features/settings/diagnostics";
import { COMPUTERS_ADDRESS, computerAddress, useComputers } from "../app-shell/computers";
import { APP_PLACES } from "../app-shell/places";
import { BesideList, useBeside } from "../shared/BesideList";
import { useAppPrefs } from "../shared/appPrefs";
import { nowIso, unpaired, useRefreshOnLink } from "../shared/refresh";
import { useResource } from "../shared/resource";
import { AboutPage } from "./AboutPage";
import { AgentViewPage } from "./AgentViewPage";
import { AppearancePage } from "./AppearancePage";
import { FeedPage } from "./FeedPage";
import { NewChatPage, type NewChatSheet } from "./NewChatPage";
import { SettingsList } from "./SettingsList";
import { ExampleFundPage, NotificationsPage, VoicePage } from "./SoonPages";
import { TabsPage } from "./TabsPage";
import { TroubleshootingPage } from "./TroubleshootingPage";
import type { ListedModels, NewChatChoices } from "./newChat";
import { FIRST_SETTINGS_PAGE, SETTINGS_ROOT, settingsPageAddress, type SettingsPageId } from "./pages";
import { useAppUpdate, type AppUpdate } from "./useAppUpdate";
import { useComputerUpdate } from "./useComputerUpdate";

// Settings of the phone and the tablet: the list, and the page the address names. A landscape tablet has them side by side,
// with Appearance open until another is chosen. What the choices change is this device's own (`useAppPrefs`); the versions and
// the update are those of the computer the app is on, and nothing is asked of it before a page needs it.

export interface AppSettingsProps {
  page: SettingsPageId | null;
  navigate: (address: string) => void;
}

export function AppSettings(props: AppSettingsProps) {
  const { computer, pairing } = useConnection();
  const app = useAppUpdate();
  // A computer's update, versions and agents are its own: another computer starts anew.
  return <OnComputer key={`${computer} ${pairing?.deviceId}`} {...props} app={app} />;
}

function OnComputer({ page, navigate, app }: AppSettingsProps & { app: AppUpdate }) {
  const { transport, state: link } = useConnection();
  const { state: computers, current } = useComputers();
  const update = useComputerUpdate(transport);
  const beside = useBeside();
  const computer = computers.data?.find((row) => row.id === current) ?? null;
  const onBack = () => navigate(SETTINGS_ROOT);
  const pages: Readonly<Record<SettingsPageId, () => ReactNode>> = {
    appearance: () => <AppearancePage onBack={onBack} />,
    tabs: () => <TabsPage onBack={onBack} />,
    feed: () => <FeedPage onBack={onBack} />,
    "agent-view": () => <AgentViewPage onBack={onBack} />,
    "new-chat": () => <NewChat transport={transport} onBack={onBack} />,
    voice: () => <VoicePage onBack={onBack} />,
    notifications: () => <NotificationsPage onBack={onBack} onActivity={() => navigate(APP_PLACES.activity.address)} />,
    "example-fund": () => <ExampleFundPage onBack={onBack} />,
    troubleshooting: () => (
      <Troubleshooting transport={transport} computer={computer} onComputers={() => navigate(computer ? computerAddress(computer.id) : COMPUTERS_ADDRESS)} onBack={onBack} />
    ),
    about: () => <About transport={transport} connected={link === "connected"} app={app} update={update} onBack={onBack} />,
  };
  return (
    <BesideList
      list={
        <SettingsList
          open={page ?? (beside ? FIRST_SETTINGS_PAGE : null)}
          computer={computer}
          computers={computers.data?.length ?? null}
          onOpen={(id) => navigate(settingsPageAddress(id))}
          onComputers={() => navigate(COMPUTERS_ADDRESS)}
        />
      }
      detail={page ? pages[page]() : undefined}
      first={pages[FIRST_SETTINGS_PAGE]()}
      hint={{ icon: "settings", title: "Settings", text: "Choose a setting to open it here." }}
    />
  );
}

const appVersion = (): string => Application.nativeApplicationVersion || "0.1.0";

/** The versions of the computer, asked when a page needs them and again when it answers after it did not. */
function useVersions(transport: Transport | null) {
  const { state } = useConnection();
  const versions = useResource<VersionInfo>((signal) => (transport ? read<VersionInfo>(transport, argv.version(), signal) : unpaired()), { now: nowIso });
  const missing = versions.state.data === null;
  useRefreshOnLink(state === "connected", () => {
    if (missing) {
      versions.retry();
    }
  });
  return versions;
}

type OfAbout = Omit<Parameters<typeof AboutPage>[0], "state" | "appVersion" | "device" | "onRetry">;

function About({ transport, ...page }: OfAbout & { transport: Transport | null }) {
  const { pairing, meResponse } = useConnection();
  const { state, retry } = useVersions(transport);
  const device: ThisDevice | null = pairing ? { id: pairing.deviceId, name: meResponse?.name || pairing.deviceName, paired_at: pairing.pairedAt } : null;
  return <AboutPage {...page} state={state} appVersion={appVersion()} device={device} onRetry={retry} />;
}

/** How long the page says that the diagnostics are copied. */
const COPIED_MS = 2_000;

function Troubleshooting({ transport, computer, onComputers, onBack }: { transport: Transport | null; computer: Computer | null; onComputers: () => void; onBack: () => void }) {
  const { state: link, pairing, server, recentErrors, opening, open } = useConnection();
  const { state, retry } = useVersions(transport);
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const copy = async () => {
    const versions = state.data ? `${state.data.version} (engine ${state.data.engine}, python ${state.data.python})` : null;
    await Clipboard.setStringAsync(buildDiagnostics({ appVersion: appVersion(), connectionState: link, pairing, server, serverVersion: versions, recentErrors }));
    setCopied(true);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopied(false), COPIED_MS);
  };
  return (
    <TroubleshootingPage
      state={state}
      computer={computer}
      trying={computer !== null && computer.id === opening}
      copied={copied}
      onTry={() => {
        if (computer) {
          void open(computer.id);
        }
      }}
      onCopy={() => void copy()}
      onRetry={retry}
      onComputers={onComputers}
      onBack={onBack}
    />
  );
}

const nobody: Pick<ChatsApi, "agents" | "harnesses" | "models"> = { agents: unpaired, harnesses: unpaired, models: unpaired };

/** The agents and the harnesses are read when the page opens; the models of a harness that lists none are asked for when
 * the choice of a model is open, or when that harness is the chosen one. */
function NewChat({ transport, onBack }: { transport: Transport | null; onBack: () => void }) {
  const { state: link } = useConnection();
  const { prefs } = useAppPrefs();
  const [api] = useState(() => (transport ? createChatsApi(transport) : nobody));
  const [sheet, setSheet] = useState<NewChatSheet | null>(null);
  const [listed, setListed] = useState<ListedModels>({});
  const { state, retry } = useResource<NewChatChoices>(
    async (signal) => {
      const [agents, harnesses] = await Promise.all([api.agents(signal), api.harnesses(signal)]);
      return { agents: agents.items, harnesses };
    },
    { now: nowIso },
  );
  const missing = state.data === null;
  useRefreshOnLink(link === "connected", () => {
    if (missing) {
      retry();
    }
  });

  const wanted = state.data?.harnesses.find(
    (harness) => harness.state === "ready" && harness.models.length === 0 && listed[harness.id] === undefined && (sheet === "model" || harness.id === prefs.newChat.harness),
  );
  // One harness after the other: the computer may have to start each of them to ask it.
  useEffect(() => {
    if (!wanted) {
      return undefined;
    }
    const controller = new AbortController();
    const keep = (models: ListedModels[string]) => {
      if (!controller.signal.aborted) {
        setListed((before) => ({ ...before, [wanted.id]: models ?? null }));
      }
    };
    api.models(wanted, controller.signal).then(keep, () => keep(null));
    return () => controller.abort();
  }, [api, wanted]);

  return (
    <NewChatPage
      state={state}
      listed={listed}
      sheet={sheet}
      onSheet={setSheet}
      onModels={(harness) => setListed((before) => Object.fromEntries(Object.entries(before).filter(([id]) => id !== harness)))}
      onRetry={retry}
      onBack={onBack}
    />
  );
}

import type { ReactElement } from "react";
import type { AgentRow } from "../../../design/contract/agents";
import type { AppPrefs } from "../../../design/contract/appPrefs";
import { ApiError, type ErrorView, type ScreenState } from "../../../design/contract/common";
import type { Computer } from "../../../design/contract/computers";
import type { HarnessModel, HarnessRow } from "../../../design/contract/providers";
import { noop } from "../../../design/primitives/__tests__/harness";
import { BesideList, useBeside } from "../../shared/BesideList";
import { COMPUTERS, Frame, NOW_ISO } from "../../shared/__tests__/states";
import { fullState } from "../../shared/state";
import { AppearancePage } from "../AppearancePage";
import { SettingsList } from "../SettingsList";
import type { SettingsPageId } from "../pages";

// Settings as the app draws it: the list, the page an address opens, and both side by side on a landscape tablet.

export type Locale = "en" | "vi";
export const words = (locale: Locale, en: string, vi: string) => (locale === "vi" ? vi : en);

export const full = <T,>(data: T): ScreenState<T> => fullState(data, NOW_ISO);
export const FAILURE: ErrorView = new ApiError({ code: "NETWORK", message: "Cannot reach the PC.", problems: [], retryable: true, command: null }).view;
/** What every read of a computer says that this device has no key for. */
export const NO_KEY: ErrorView = new ApiError({ code: "NOT_PAIRED", message: "Not paired with a PC.", problems: [], retryable: false, command: null }).view;

export interface Drawn {
  page?: SettingsPageId;
  detail?: ReactElement;
  prefs?: Partial<AppPrefs> | undefined;
  computers?: ScreenState<Computer[]>;
  onOpen?: (page: SettingsPageId) => void;
  onComputers?: () => void;
}

function Picture({ page, detail, computers = full([...COMPUTERS]), onOpen = noop, onComputers = noop }: Drawn) {
  const beside = useBeside();
  return (
    <BesideList
      list={
        <SettingsList
          open={page ?? (beside ? "appearance" : null)}
          computer={computers.data?.[0] ?? null}
          computers={computers.data?.length ?? null}
          onOpen={onOpen}
          onComputers={onComputers}
        />
      }
      detail={detail ?? (beside ? <AppearancePage onBack={noop} /> : undefined)}
      hint={{ icon: "settings", title: "Settings", text: "Choose a setting to open it here." }}
    />
  );
}

export const at = (drawn: Drawn = {}): ReactElement => (
  <Frame address={drawn.page ? `/settings/${drawn.page}` : "/settings"} computers={drawn.computers} prefs={drawn.prefs}>
    <Picture {...drawn} />
  </Frame>
);

const agent = (id: string, name: string, description: string, more: Partial<AgentRow> = {}): AgentRow => ({
  id,
  name,
  description,
  kind: "bot",
  enabled: true,
  department: null,
  is_head: false,
  harness: { name: "claude", model: null },
  reasoning: null,
  status: "idle",
  avatar: null,
  ...more,
});
export const CHIEF = agent("father", "father", "Leads the desk", { kind: "father" });
export const RESEARCHER = agent("researcher", "Minh", "Looks for alphas");
export const SLEEPER = agent("sleeper", "Lan", "Reads the news", { enabled: false, status: "off" });
export const AGENTS = [CHIEF, RESEARCHER, SLEEPER];

export const model = (id: string, name: string, note: string | null = null): HarnessModel => ({ id, name, note, isDefault: false, levels: [], defaultLevel: null });
export const HARNESSES: HarnessRow[] = [
  { id: "claude", name: "Claude", state: "ready", models: [model("opus", "Opus 5.5", "For hard problems"), model("haiku", "Haiku 5.5", "Quick answers")] },
  { id: "codex", name: "Codex", state: "sign-in", models: [] },
];

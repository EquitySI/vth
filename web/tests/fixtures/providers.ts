import { PROVIDER_IDS, type ProviderId, type ProviderInfo, type ProviderModel, type ProviderState } from "../../src/design/contract/providers";

// A test fixture: nine harnesses, six ready, two that need a sign-in (agy, devin) and one not found (grok).
const model = (id: string, name: string, isDefault = false): ProviderModel => ({ id, name, isDefault });

const LEVELS = ["low", "medium", "high", "xhigh"];

const MODELS: Record<ProviderId, ProviderModel[]> = {
  agy: [model("agy-pro", "Gemini Pro", true), model("agy-flash", "Gemini Flash")],
  claude: [model("sonnet", "Sonnet 5.5", true), model("opus", "Opus 5.5"), model("haiku", "Haiku 5.5")],
  codex: [model("gpt-codex", "GPT Codex", true), model("gpt-codex-mini", "GPT Codex mini")],
  devin: [model("devin-default", "Devin default", true)],
  grok: [model("grok-code", "Grok code", true)],
  omp: [model("omp-fast", "omp fast", true), model("omp-deep", "omp deep")],
  opencode: [model("opencode-small", "opencode small", true), model("opencode-large", "opencode large")],
  pi: [model("pi-large", "Pi large", true), model("pi-small", "Pi small")],
  qwen: [model("qwen3-coder", "Qwen3 coder", true)],
};

const EFFORTS: Record<ProviderId, string[]> = {
  agy: [],
  claude: [...LEVELS, "max"],
  codex: LEVELS,
  devin: [],
  grok: ["low", "high"],
  omp: ["low", "medium", "high"],
  opencode: [],
  pi: ["off", "minimal", ...LEVELS],
  qwen: [],
};

const STATE: Record<ProviderId, ProviderState> = {
  agy: "needs-login",
  claude: "ready",
  codex: "ready",
  devin: "needs-login",
  grok: "not-installed",
  omp: "ready",
  opencode: "ready",
  pi: "ready",
  qwen: "ready",
};

const HINT: Record<ProviderState, (id: ProviderId) => string | null> = {
  ready: () => null,
  "needs-login": (id) => `Sign in on the PC: vth chat login ${id}`,
  "not-installed": (id) => `Not found on this computer: install ${id}, then run vth chat harnesses`,
};

export const PROVIDER_NAMES: Record<ProviderId, string> = { agy: "agy", claude: "claude", codex: "codex", devin: "devin", grok: "grok", omp: "omp", opencode: "opencode", pi: "pi", qwen: "qwen" };

export function providerCatalog(): ProviderInfo[] {
  return PROVIDER_IDS.map((id) => ({ id, name: PROVIDER_NAMES[id], state: STATE[id], hint: HINT[STATE[id]](id), models: MODELS[id], efforts: EFFORTS[id] }));
}


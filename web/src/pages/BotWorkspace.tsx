import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useMemo } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { botShow, departmentsList } from "../api/bots";
import { ApiError, errorText } from "../api/cli";
import { Page } from "../components/Layout";
import { BotAvatar } from "../components/bots/BotAvatar";
import { BOT_TABS, ChatTab } from "../components/bots/tabs";
import { Badge, Loading, Tabs } from "../components/ui";
import { type MessageKey, useI18n } from "../lib/i18n";
import { BotRuns } from "../screens/schedules/BotRuns";
import { createSchedulesApi } from "../screens/schedules/client";

const TAB_LABELS: Record<string, MessageKey> = {
  chat: "botWs.tab.chat",
  instructions: "botWs.tab.instructions",
  skills: "botWs.tab.skills",
  memory: "botWs.tab.memory",
  files: "botWs.tab.files",
  schedules: "botWs.tab.schedules",
  settings: "botWs.tab.settings",
  activity: "botWs.tab.activity",
};

export function BotWorkspace() {
  const { t } = useI18n();
  const { id } = useParams<{ id: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const schedulesApi = useMemo(() => createSchedulesApi(), []);

  const botQuery = useQuery({
    queryKey: ["bots", id],
    queryFn: () => botShow(id!),
    enabled: Boolean(id),
  });

  const deptsQuery = useQuery({
    queryKey: ["departments"],
    queryFn: () => departmentsList(),
  });

  if (botQuery.isLoading) {
    return (
      <Page title={t("botWs.title")}>
        <Loading label={t("botWs.loading")} />
      </Page>
    );
  }

  if (botQuery.isError) {
    const error = botQuery.error;
    const isNotFound =
      (error instanceof ApiError && error.kind === "BOT_NOT_FOUND") ||
      (error as { status?: number })?.status === 404;

    if (isNotFound) {
      return (
        <Page title={t("botWs.title")}>
          <div className="card p-8 border-line bg-panel flex flex-col items-center justify-center gap-4 text-center">
            <p className="text-muted text-sm">
              {t("botWs.notFound")}
            </p>
            <Link to="/bots" className="btn btn-primary">
              <ArrowLeft size={14} /> {t("botWs.back")}
            </Link>
          </div>
        </Page>
      );
    }

    return (
      <Page title={t("botWs.title")}>
        <div className="card p-6 border-line bg-panel flex flex-col items-center justify-center gap-3 text-center">
          <p className="text-bad text-sm font-medium whitespace-pre-wrap">{errorText(error)}</p>
          <button type="button" className="btn" onClick={() => void botQuery.refetch()}>
            {t("bots.retry")}
          </button>
        </div>
      </Page>
    );
  }

  const bot = botQuery.data;
  if (!bot) return null;

  const isFather = bot.kind === "father" || bot.id === "father";

  // Tab definitions: Activity only for Father
  const availableTabs = isFather
    ? ["chat", "instructions", "skills", "memory", "files", "schedules", "settings", "activity"]
    : ["chat", "instructions", "skills", "memory", "files", "schedules", "settings"];

  const currentTab = searchParams.get("tab") ?? "chat";
  const activeTab = availableTabs.includes(currentTab) ? currentTab : "chat";
  const currentSession = searchParams.get("session");

  const handleTabChange = (newTab: string) => {
    const nextParams = new URLSearchParams(searchParams);
    nextParams.set("tab", newTab);
    if (!currentSession) {
      nextParams.delete("session");
    }
    setSearchParams(nextParams);
  };

  const departments = deptsQuery.data?.items ?? [];
  const dept = bot.department ? departments.find((d) => d.id === bot.department) : null;
  const deptName = dept?.name ?? bot.department;

  const tabOptions = availableTabs.map((tab) => {
    const label = TAB_LABELS[tab];
    return { id: tab, label: label ? t(label) : tab };
  });

  const TabComponent = (BOT_TABS[activeTab] ?? ChatTab) as React.ComponentType<{ bot: typeof bot }>;

  return (
    <div className="flex flex-col gap-5 px-6 pb-16 pt-5">
      {/* Header */}
      <div className="flex flex-col gap-4 border-b border-line pb-4">
        <div className="flex items-center gap-2 text-xs text-muted">
          <Link to="/bots" className="hover:text-fg flex items-center gap-1">
            <ArrowLeft size={13} /> {t("bots.title")}
          </Link>
          <span>/</span>
          <span className="text-fg font-medium">{bot.name}</span>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-center gap-3.5 min-w-0">
            <BotAvatar bot={bot} size={42} />
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h1 className="text-xl font-bold text-fg tracking-tight">{bot.name}</h1>
                <span className="font-mono text-sm text-muted">@{bot.id}</span>
                {isFather && <Badge kind="accent">{t("bots.chiefOfStaff")}</Badge>}
                {bot.is_head && deptName && (
                  <Badge kind="accent">{t("botWs.headOf", { name: deptName })}</Badge>
                )}
                {!bot.enabled && <Badge kind="warn">{t("bots.disabled")}</Badge>}
              </div>
              <div className="mt-1 flex items-center gap-2 text-xs text-muted">
                {deptName && <span>{t("botWs.departmentColon")} <strong className="text-fg font-normal">{deptName}</strong></span>}
                {deptName && <span>·</span>}
                <span>{bot.harness.name ?? t("bots.default")} · {bot.harness.model ?? t("bots.default")}</span>
              </div>
            </div>
          </div>

          <div className="shrink-0">
            <Tabs value={activeTab} options={tabOptions} onChange={handleTabChange} />
          </div>
        </div>
      </div>

      {/* Tab content */}
      {activeTab === "chat" && (
        <div data-testid="bot-runs">
          <BotRuns
            api={schedulesApi}
            now={() => new Date().toISOString()}
            bot={bot.id}
            onOpenSession={(session) => navigate(`/chat?session=${encodeURIComponent(session)}`)}
            onAllRuns={() => navigate(`/bots/schedules/runs?range=7d&bot=${encodeURIComponent(bot.id)}`)}
          />
        </div>
      )}

      <div className="min-h-[400px]">
        <TabComponent bot={bot} />
      </div>
    </div>
  );
}

import { Crown } from "lucide-react";
import { useI18n } from "../../lib/i18n";

export interface BotAvatarProps {
  bot: {
    id: string;
    name?: string;
    kind?: string;
  };
  size?: number;
  className?: string;
}

export function BotAvatar({ bot, size = 32, className = "" }: BotAvatarProps) {
  const { t } = useI18n();
  const isFather = bot.kind === "father" || bot.id === "father";
  const initial = (bot.name?.trim()?.[0] || bot.id?.[0] || "?").toUpperCase();

  if (isFather) {
    return (
      <div
        className={`inline-flex items-center justify-center rounded-full bg-accent text-white shadow-sm font-semibold shrink-0 ${className}`}
        style={{ width: size, height: size }}
        aria-hidden="true"
        title={t("bots.chiefOfStaff")}
      >
        <Crown size={Math.round(size * 0.55)} />
      </div>
    );
  }

  return (
    <div
      className={`inline-flex items-center justify-center rounded-full bg-panel2 border border-line text-fg font-semibold shrink-0 text-xs ${className}`}
      style={{ width: size, height: size }}
      aria-hidden="true"
      title={bot.name || bot.id}
    >
      {initial}
    </div>
  );
}

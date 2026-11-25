import type { Check } from "../../api/connectors";
import { useI18n } from "../../lib/i18n";
import { Badge } from "../ui";

/** The `doctor` checks: ok or the fix to apply. */
export function DoctorList({ checks }: { checks: Check[] }) {
  const { t } = useI18n();
  return (
    <ul className="flex flex-col gap-1" aria-label={t("connectors.doctorChecks")}>
      {checks.map((c) => (
        <li key={c.name} className="flex flex-wrap items-baseline gap-2">
          <Badge kind={c.ok ? "up" : "down"}>{t(c.ok ? "connectors.ok" : "connectors.fix")}</Badge>
          <span className="font-medium">{c.name}</span>
          <span className="text-muted">{c.detail}</span>
          {!c.ok && c.fix && <span className="text-warn">{t("connectors.fixLine", { fix: c.fix })}</span>}
        </li>
      ))}
    </ul>
  );
}

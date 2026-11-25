import type { Descriptor } from "../../api/connectors";
import { useI18n } from "../../lib/i18n";
import { markup } from "../RichText";
import { Badge, Empty } from "../ui";

/** The installed connectors: name, description, environments and capability chips. */
export function ConnectorList({ connectors, selected, onSelect }: { connectors: Descriptor[]; selected: string | null; onSelect: (id: string) => void }) {
  const { t } = useI18n();
  if (connectors.length === 0) {
    return (
      <Empty>{markup(t("connectors.noneInstalled"))}</Empty>
    );
  }
  return (
    <ul className="flex flex-col gap-2" aria-label={t("connectors.title")}>
      {connectors.map((c) => {
        const caps = c.capabilities;
        const chips = [
          ...caps.markets,
          ...caps.order_types,
          ...(caps.supports_cancel ? [t("connectors.chipCancel")] : []),
          ...(caps.supports_partial_fill ? [t("connectors.chipPartialFills")] : []),
          ...(caps.supports_stream ? [t("connectors.chipStream")] : []),
        ];
        return (
          <li key={c.id}>
            <button
              className={`card w-full p-3 text-left ${selected === c.id ? "border-accent" : ""}`}
              aria-pressed={selected === c.id}
              onClick={() => onSelect(c.id)}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold">{c.name}</span>
                <span className="text-xs text-muted">{c.id} · v{c.version}</span>
              </div>
              <p className="mt-1 text-muted">{c.description}</p>
              <div className="mt-2 flex flex-wrap gap-1">
                {caps.environments.map((e) => <Badge key={e} kind={e === "LIVE" ? "warn" : "accent"}>{e.toLowerCase()}</Badge>)}
                {chips.map((chip) => <Badge key={chip}>{chip}</Badge>)}
              </div>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

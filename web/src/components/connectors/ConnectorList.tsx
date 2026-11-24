import type { Descriptor } from "../../api/connectors";
import { Badge, Empty } from "../ui";

/** The installed connectors: name, description, environments and capability chips. */
export function ConnectorList({ connectors, selected, onSelect }: { connectors: Descriptor[]; selected: string | null; onSelect: (id: string) => void }) {
  if (connectors.length === 0) {
    return (
      <Empty>
        No connectors are installed. Install a connector package that registers itself in the
        {" "}<code>vector_trading.connectors</code> entry-point group, then reload this page.
      </Empty>
    );
  }
  return (
    <ul className="flex flex-col gap-2" aria-label="Connectors">
      {connectors.map((c) => {
        const caps = c.capabilities;
        const chips = [
          ...caps.markets,
          ...caps.order_types,
          ...(caps.supports_cancel ? ["cancel"] : []),
          ...(caps.supports_partial_fill ? ["partial fills"] : []),
          ...(caps.supports_stream ? ["stream"] : []),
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

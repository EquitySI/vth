import { Segmented } from "../../../design/primitives";

// The two parts of /live/connectors: the venues and the access a program is given to read or act (the Connections page).
// The switch is the address: `?view=export` is the second.

export type ConnectorsPart = "venues" | "export";

export const connectorsPartOf = (query: URLSearchParams): ConnectorsPart => (query.get("view") === "export" ? "export" : "venues");

export const connectorsAddress = (part: ConnectorsPart): string => (part === "export" ? "/live/connectors?view=export" : "/live/connectors");

export function ConnectorsSwitch({ part, onPart }: { part: ConnectorsPart; onPart: (part: ConnectorsPart) => void }) {
  return (
    <Segmented
      label="Connectors page"
      size="sm"
      value={part}
      options={[
        { value: "venues", label: "Venues" },
        { value: "export", label: "Export access" },
      ]}
      onChange={(value) => onPart(value === "export" ? "export" : "venues")}
    />
  );
}

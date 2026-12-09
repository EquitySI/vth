import { useQueryClient } from "@tanstack/react-query";
import type { LiveAccount } from "../../design/contract/overview";
import type { PaletteAction } from "../../design/contract/palette";
import { CommandPalette } from "../../screens/command-palette/CommandPalette";
import { paletteEntries } from "./paletteEntries";
import type { RouteTable } from "./routeTable";

// The Command palette over every view (Ctrl+K): its entries are the routes with a handle, the fixed actions, the
// accounts and what the pages cached. What each action does is the shell's to say.

export interface PaletteHostProps {
  table: RouteTable;
  accounts: readonly LiveAccount[];
  recent: readonly string[];
  onUse: (id: string) => void;
  onOpen: (address: string) => void;
  onAction: (action: PaletteAction) => void;
  onClose: () => void;
}

export function PaletteHost({ table, accounts, recent, onUse, onOpen, onAction, onClose }: PaletteHostProps) {
  const qc = useQueryClient();
  return (
    <CommandPalette
      api={{ entries: () => paletteEntries(table, accounts, qc) }}
      recent={recent}
      onUse={onUse}
      onOpen={onOpen}
      onAction={onAction}
      onClose={onClose}
    />
  );
}

import { useState, type ReactNode } from "react";
import { usePathname } from "expo-router";
import { useConnection } from "../../connection/provider";
import { useOpenAddress } from "../app-shell/AppShell";
import { useChatApi } from "../chat/ChatScreen";
import { ChatDock } from "./ChatDock";
import { dockAllowed } from "./dock";

/**
 * The chat side panel for the shell's `chatPanel` (Spec 39 section 9.3): the panel on every view but Chat, with the PC
 * paired. The shell draws it from 1 100 pt; below that nothing mounts. Its close button hides it until another view
 * opens.
 */
export function useChatPanel(): ReactNode | undefined {
  const pathname = usePathname();
  const { transport } = useConnection();
  const navigate = useOpenAddress();
  const api = useChatApi();
  const [closedOn, setClosedOn] = useState<string | null>(null);
  if (!transport || !dockAllowed(pathname) || closedOn === pathname) {
    return undefined;
  }
  return <ChatDock api={api} navigate={navigate} onClose={() => setClosedOn(pathname)} />;
}

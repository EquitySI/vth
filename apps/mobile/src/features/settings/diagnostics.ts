import { Platform } from "react-native";
import { classifyHost } from "../../connection/address";
import type { SafePairing } from "../../connection/provider";
import type { ServerInfo } from "../../api/pairing";

export interface DiagnosticsContext {
  appVersion: string;
  connectionState: string;
  pairing: SafePairing | null;
  server: ServerInfo | null;
  recentErrors?: {
    time: string;
    kind: string;
    code: string;
    command: string;
  }[];
}

export function buildDiagnostics(ctx: DiagnosticsContext): string {
  const lines: string[] = [
    `app_version: ${ctx.appVersion}`,
    `platform: ${Platform.OS}`,
    `os_version: ${String(Platform.Version)}`,
    `connection_state: ${ctx.connectionState}`,
  ];

  if (ctx.pairing) {
    const addressClass = classifyHost(ctx.pairing.host);
    lines.push(`server_name: ${ctx.server?.name || ctx.pairing.serverName}`);
    lines.push(`server_version: ${ctx.server?.version || ctx.pairing.serverVersion}`);
    lines.push(`endpoint: ${ctx.pairing.host}:${ctx.pairing.port}`);
    lines.push(`address_class: ${addressClass}`);
    lines.push(`device_id: ${ctx.pairing.deviceId}`);
    lines.push(`device_name: ${ctx.pairing.deviceName}`);
    lines.push(`home_label: ${ctx.server?.home_label || ctx.pairing.homeLabel}`);
  } else {
    lines.push("pairing: none");
  }

  if (ctx.recentErrors && ctx.recentErrors.length > 0) {
    lines.push("errors:");
    for (const err of ctx.recentErrors.slice(-10)) {
      lines.push(`  ${err.time} ${err.kind} ${err.code} ${err.command}`);
    }
  }

  return lines.join("\n");
}

import { Platform } from "react-native";
import { classifyHost } from "../../connection/address";
import type { SafePairing } from "../../connection/provider";
import type { ServerInfo } from "../../api/pairing";

export interface DiagnosticError {
  time: string;
  kind: string;
  code: string;
  command: string | string[];
}

export interface DiagnosticsContext {
  appVersion: string;
  connectionState: string;
  pairing: SafePairing | null;
  server: ServerInfo | null;
  serverVersion?: string | null;
  recentErrors?: readonly DiagnosticError[];
}

const SINGLE_WORD_COMMANDS = new Set([
  "pair",
  "unpair",
  "version",
  "me",
  "status",
  "health",
  "connect",
]);

/**
 * Extracts only the command path (e.g. "chat send", "runs show", "pair"),
 * stripping any arguments, flags, tokens, prompts, or messages.
 */
export function extractCommandPath(command: string | string[]): string {
  const parts: string[] = Array.isArray(command)
    ? command
    : command.trim().split(/\s+/);

  if (parts.length === 0 || !parts[0]) {
    return "unknown";
  }

  const first = parts[0].toLowerCase();
  if (SINGLE_WORD_COMMANDS.has(first)) {
    return first;
  }

  const pathParts: string[] = [];
  for (const part of parts) {
    if (part.startsWith("-")) break;
    // Discard any part that looks like a token, hash, or pairing code
    if (/[0-9a-fA-F]{16,}/.test(part) || /^[A-Z0-9]{4}-?[A-Z0-9]{4}$/i.test(part)) {
      break;
    }
    pathParts.push(part);
    if (pathParts.length >= 2) break;
  }

  return pathParts.join(" ") || "unknown";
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
    lines.push(`host:port: ${ctx.pairing.host}:${ctx.pairing.port}`);
    lines.push(`address_class: ${addressClass}`);
    lines.push(`device_id: ${ctx.pairing.deviceId}`);
    lines.push(
      `server_version: ${
        ctx.serverVersion || ctx.server?.version || ctx.pairing.serverVersion
      }`
    );
  } else {
    lines.push("server_name: none");
    lines.push("host:port: none");
    lines.push("address_class: none");
    lines.push("device_id: none");
    lines.push("server_version: none");
  }

  if (ctx.recentErrors && ctx.recentErrors.length > 0) {
    lines.push("errors:");
    for (const err of ctx.recentErrors.slice(-10)) {
      const cmdPath = extractCommandPath(err.command);
      lines.push(`  ${err.time} ${err.kind} ${err.code} ${cmdPath}`);
    }
  }

  return lines.join("\n");
}

import { me, type MeResponse, type ServerInfo } from "../api/pairing";
import type { Pairing } from "./store";

export const HEALTH_CHECK_INTERVAL_MS = 30000;
export const HEALTH_CHECK_TIMEOUT_MS = 5000;

export async function checkHealth(
  pairing: Pairing,
  fetchFn?: typeof fetch
): Promise<ServerInfo> {
  const res = await me(pairing, { timeoutMs: HEALTH_CHECK_TIMEOUT_MS, fetchFn });
  return res.server;
}

export async function checkHealthMe(
  pairing: Pairing,
  fetchFn?: typeof fetch
): Promise<MeResponse> {
  return await me(pairing, { timeoutMs: HEALTH_CHECK_TIMEOUT_MS, fetchFn });
}

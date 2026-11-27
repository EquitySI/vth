import type { APIRequestContext } from "@playwright/test";

/** Runs `vth <argv>` through the gateway (the browser tests seed and clean up with commands). */
export const cli = (request: APIRequestContext, argv: string[]) =>
  request.post("/api/v1/cli", { data: { argv } });

/** A synthetic download; the command ends when the download has finished. */
export const download = (request: APIRequestContext, id: string, symbols: string[], interval = "1d", start = "2024-01-01", end = "2024-06-01") =>
  cli(request, ["data", "download", "--source", "synthetic", "--market", "random-walk", "--symbols", symbols.join(","), "--id", id, "--interval", interval, "--start", start, "--end", end]);

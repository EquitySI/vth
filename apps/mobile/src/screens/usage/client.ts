import { argv } from "../../api/argv";
import { read } from "../../api/bots";
import type { Transport } from "../../api/transport";
import type { UsageSummaryResult } from "../../api/types";
import { ApiError } from "../../design/contract/common";
import { UPDATE_COMPUTER } from "../chat/client";
import { startOf, usageOf, type Usage, type UsagePeriod } from "./usage";

/** The sums of the three periods on one computer, as they are at `now`. */
export async function readUsage(transport: Transport, now: Date, signal?: AbortSignal): Promise<Usage> {
  const of = (period: UsagePeriod) => read<UsageSummaryResult>(transport, argv.usageSummary(startOf(period, now)), signal);
  try {
    const [today, week, month] = await Promise.all([of("today"), of("week"), of("month")]);
    return usageOf({ today, week, month });
  } catch (error) {
    // A vth from before the command refuses it.
    throw error instanceof ApiError && error.view.code === "FORBIDDEN_COMMAND" ? new ApiError({ ...error.view, message: UPDATE_COMPUTER }) : error;
  }
}

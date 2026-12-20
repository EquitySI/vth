import { stream } from "../../api/cli";
import { ApiError } from "../../design/contract/common";
import type { DoctorCheck } from "../../design/contract/connectors";

// The health check with its steps: `connectors doctor KEY` as a stream, whose `check` events say how many checks are done
// of how many ("k of n done"). The answer is the document the command ends with; a check that failed is still an answer
// (the command exits 3 with the document), only a command that did not finish rejects.

export type DoctorSteps = (key: string, onStep: (done: number, total: number) => void) => Promise<DoctorCheck[]>;

export const doctorSteps: DoctorSteps = async (key, onStep) => {
  const handle = await stream(["connectors", "doctor", key], (event) => {
    if (event.event === "check" && typeof event.done === "number" && typeof event.total === "number") {
      onStep(event.done, event.total);
    }
  });
  const envelope = await handle.done;
  const checks = (envelope.data as { checks?: DoctorCheck[] } | undefined)?.checks;
  if (checks) {
    return checks;
  }
  throw new ApiError({
    code: envelope.error?.code ?? "ERROR",
    message: envelope.error?.message ?? "The health check did not finish.",
    problems: [],
    retryable: true,
    command: "connectors doctor",
  });
};

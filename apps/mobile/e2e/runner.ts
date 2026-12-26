// Mobile E2E runner (Spec 30 section 8.3).
//
// Started by `scripts/mobile_e2e.py` with `node --import ./e2e/register.mjs ./e2e/runner.ts`.
// It talks to a real remote server through the app's own API modules: it pairs with the address
// from the PC's link and the typed code, as the Pair screen does. It prints one JSON milestone per
// step on stdout, and waits on stdin for a second code and for the orchestrator to revoke the
// device. The token and the pairing code never appear in a milestone or in the runner's stderr.
//
// This file holds the order of the steps; the steps of each area are in a file of their own.
import { activitySteps, alertSteps } from "./alerts";
import { agentSteps } from "./agents";
import { cancelSteps, chatStep, detachedStep, heldStep, homeStep, newChatStep } from "./chat";
import { milestone } from "./client";
import { feedStep } from "./feed";
import { liveSteps } from "./live";
import { pairSteps } from "./pair";
import { forbiddenStep, runsStep } from "./research";
import { auditStep, revokeSteps } from "./revoke";

async function main(): Promise<void> {
  const phone = await pairSteps();
  const bot = process.env.VT_E2E_BOT;
  await runsStep(phone);
  await feedStep(phone, bot);

  await chatStep(phone);
  await newChatStep(phone);
  await cancelSteps(phone);
  await detachedStep(phone);
  await forbiddenStep(phone);

  const account = process.env.VT_E2E_ACCOUNT;
  if (account) {
    await liveSteps(phone, account);
    await activitySteps(phone, await alertSteps(phone, account));
  }
  if (bot) {
    await agentSteps(phone, bot);
    await homeStep(phone, bot);
  }

  const audit = auditStep(phone);
  await revokeSteps(phone, await heldStep(phone), audit);
  milestone("ok", { device_id: phone.pairing.deviceId });
}

void main().then(
  () => {
    process.stdin.pause();
    process.stdin.destroy();
  },
  (error: unknown) => {
    const message = error instanceof Error ? error.message : String(error);
    milestone("failed", { error: message });
    process.exitCode = 1;
    process.stdin.pause();
    process.stdin.destroy();
  }
);

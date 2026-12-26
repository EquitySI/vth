// The audit log, and the end of the pairing: the PC revokes the device.
import { RemoteError, UNPAIRED_MESSAGE } from "../src/api/errors";
import { createLiveApi } from "../src/api/live";
import { checkAudit, check, delay, milestone, readSignal, until, whoAmI, type AuditCheck, type Phone, type TwoComputers } from "./client";

export function auditStep({ home, pairing, code, chatText, slowText }: Phone): AuditCheck {
  const auditBefore = checkAudit(home, pairing.token, code, [chatText, slowText]);
  check(auditBefore.tokenAbsent, "the audit log holds the token");
  check(auditBefore.codeAbsent, "the audit log holds the pairing code");
  check(auditBefore.chatTextAbsent, "the audit log holds chat text");
  check(auditBefore.bearerAbsent, "the audit log holds an authorization header");
  check(auditBefore.storeTokenAbsent, "the remote store holds the token");
  check(auditBefore.lines >= 6, "the audit log has too few lines");
  milestone("audit", {
    lines: auditBefore.lines,
    token_absent: auditBefore.tokenAbsent,
    code_absent: auditBefore.codeAbsent,
    chat_text_absent: auditBefore.chatTextAbsent,
    bearer_absent: auditBefore.bearerAbsent,
    store_token_absent: auditBefore.storeTokenAbsent,
  });
  return auditBefore;
}

export async function revokeSteps(phone: Phone, heldId: string, auditBefore: AuditCheck): Promise<void> {
  const { home, pairing, transport, code, chatText, slowText } = phone;
  milestone("ready", { device_id: pairing.deviceId });
  const signal = await readSignal();
  check(signal === "revoked", `unexpected revoke signal: ${signal}`);

  let unauthorized: RemoteError | null = null;
  try {
    await whoAmI(pairing);
  } catch (error) {
    if (error instanceof RemoteError) {
      unauthorized = error;
    } else {
      throw error;
    }
  }
  check(unauthorized !== null, "a revoked token was still accepted");
  check(unauthorized.kind === "UNAUTHORIZED", "a revoked token returned another error");
  check(unauthorized.status === 401, "a revoked token returned another status");
  let heldError: RemoteError | null = null;
  try {
    await transport.attach!(heldId, 0, () => undefined).done;
  } catch (error) {
    if (error instanceof RemoteError) {
      heldError = error;
    } else {
      throw error;
    }
  }
  check(heldError?.kind === "UNAUTHORIZED", "a revoked device could attach to its detached call");

  await delay(250);
  const auditAfter = checkAudit(home, pairing.token, code, [chatText, slowText]);
  check(auditAfter.tokenAbsent, "the audit log holds the token after revoke");
  check(auditAfter.codeAbsent, "the audit log holds the pairing code after revoke");
  check(auditAfter.chatTextAbsent, "the audit log holds chat text after revoke");
  check(auditAfter.bearerAbsent, "the audit log holds an authorization header after revoke");
  check(auditAfter.storeTokenAbsent, "the remote store holds the token after revoke");
  check(auditAfter.lines > auditBefore.lines, "the 401 request was not audited");
  milestone("revoked", { status: unauthorized.status, kind: unauthorized.kind, revoked_at: unauthorized.details["revoked_at"] });
}

/** The first computer ended its pairing: the app shows that with the date the PC gives, asks that computer nothing more,
 * and the second one still answers and halts. */
export async function revokedOfTwoSteps({ deviceName }: Phone, { computers, first, second }: TwoComputers, haltKey: string): Promise<void> {
  const gone = computers.linkOf(first);
  await computers.check(first);
  const line = (id: string) => computers.snapshot().computers.find((one) => one.id === id);
  await until(() => line(first)?.revokedAt != null, "the app does not show that the first computer ended the pairing");
  check(line(first)?.link === null, "the app still has a link to the computer that ended the pairing");
  if (gone) {
    const refused = await createLiveApi(gone.transport, deviceName).halt(haltKey).then(() => null, (error: unknown) => error);
    check(refused instanceof Error && refused.message === UNPAIRED_MESSAGE, "a halt with the pairing that ended was not refused");
  }

  await computers.check(second);
  check(line(second)?.link?.state === "connected" && line(second)?.revokedAt === null, "the second computer does not work any more");
  const working = computers.linkOf(second);
  check(working !== null, "the second computer has no pairing");
  const live = createLiveApi(working.transport, deviceName);
  check((await live.halt(haltKey)).key === haltKey, "the second computer halted another account");
  check((await live.accounts()).find((account) => account.key === haltKey)?.halted === true, `${haltKey} of the second computer is not halted`);
  milestone("revoked_of_two", { revoked: line(first)?.serverName, revoked_at: line(first)?.revokedAt, working: line(second)?.serverName, halted: haltKey });
}

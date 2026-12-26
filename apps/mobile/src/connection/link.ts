import { createHttpTransport, formatBaseUrl } from "../api/http";
import { RemoteError, UNPAIRED_MESSAGE } from "../api/errors";
import { me, type MeResponse } from "../api/pairing";
import type { Transport } from "../api/transport";
import type { DiagnosticError } from "../features/settings/diagnostics";
import { HEALTH_CHECK_INTERVAL_MS, HEALTH_CHECK_TIMEOUT_MS } from "./health";
import { getRetryDelay, shouldAutoRetry, transition, type ConnectionEvent, type ConnectionState, type MachineContext } from "./machine";
import type { Pairing } from "./store";

// The link to one computer with one token: its transport, and whether it answers (Spec 30 section 6.6). A computer that is
// paired again gets another link, so what an old request still answers never reaches the new pairing. The transport is for
// this computer alone for as long as it lives, also when the app has turned to another one.

export interface LinkView {
  state: ConnectionState;
  /** Why it did not answer; null while it does. */
  error: string | null;
  me: MeResponse | null;
}

export interface LinkPorts {
  fetchFn?: typeof fetch | undefined;
  jitter: () => number;
  /** The view is another one. */
  changed: () => void;
  /** It answered: `me` when that was what it was asked. */
  answered: (answer: MeResponse | null) => void;
  /** It refused the token: the pairing ended. */
  refused: (error: RemoteError) => void;
  failed: (error: DiagnosticError) => void;
}

const FIRST_CHECK_TIMEOUT_MS = 10_000;

export class ComputerLink {
  readonly transport: Transport;
  view: LinkView = { state: "checking", error: null, me: null };
  private machine: MachineContext = { state: "checking", failureCount: 0 };
  private timer: ReturnType<typeof setTimeout> | undefined;
  private active = true;
  private online = true;
  private closed = false;

  constructor(
    readonly pairing: Pairing,
    private readonly ports: LinkPorts,
  ) {
    this.transport = createHttpTransport({
      baseUrl: formatBaseUrl(pairing.scheme, pairing.host, pairing.port),
      getToken: () => {
        if (this.closed) {
          throw new RemoteError("UNAUTHORIZED", UNPAIRED_MESSAGE, 401);
        }
        return pairing.token;
      },
      fp: pairing.fp,
      onUnauthorized: (error) => this.refuse(error),
      onCommandSuccess: () => this.answer(null),
      onTransportFailure: (error, argv) => this.commandFailed(error, argv),
      fetchFn: ports.fetchFn,
    });
  }

  private step(event: ConnectionEvent, view: Partial<LinkView> = {}): void {
    this.machine = transition(this.machine, event);
    this.show(view);
    this.plan();
  }

  private show(view: Partial<LinkView>): void {
    const next = { ...this.view, ...view, state: this.machine.state };
    if ((Object.keys(next) as (keyof LinkView)[]).some((key) => next[key] !== this.view[key])) {
      this.view = next;
      this.ports.changed();
    }
  }

  /** The next question, by itself: every 30 s while it answers, sooner and then slower while it does not. Nothing runs while the app is not in front or has no network. */
  private plan(): void {
    clearTimeout(this.timer);
    if (this.closed || !this.active || !this.online) {
      return;
    }
    if (this.machine.state === "connected") {
      this.timer = setTimeout(() => void this.ask(HEALTH_CHECK_TIMEOUT_MS), HEALTH_CHECK_INTERVAL_MS);
    } else if (shouldAutoRetry(this.machine)) {
      this.timer = setTimeout(() => void this.ask(HEALTH_CHECK_TIMEOUT_MS), getRetryDelay(this.machine.failureCount || 1, this.ports.jitter));
    }
  }

  /** Asks now, and says so. */
  check(timeoutMs = FIRST_CHECK_TIMEOUT_MS): Promise<void> {
    if (!this.online) {
      return Promise.resolve();
    }
    this.step({ type: "USER_RETRY" }, { error: null });
    return this.ask(timeoutMs);
  }

  private async ask(timeoutMs: number): Promise<void> {
    try {
      const answer = await me(this.pairing, { timeoutMs, fetchFn: this.ports.fetchFn });
      this.answer(answer);
    } catch (caught) {
      const error = caught instanceof RemoteError ? caught : new RemoteError("NETWORK", "Failed to reach server");
      if (error.kind === "UNAUTHORIZED") {
        this.refuse(error);
      } else if (!this.closed) {
        this.report(error, "me");
        if (this.online) {
          this.step({ type: "RETRY_FAIL", ...(error.kind === "CERTIFICATE" ? { kind: "CERTIFICATE" as const } : {}) }, { error: error.message });
        }
      }
    }
  }

  private answer(answer: MeResponse | null): void {
    if (this.closed) {
      return;
    }
    if (answer || this.machine.state !== "connected") {
      this.step({ type: answer ? "ME_SUCCESS" : "COMMAND_SUCCESS" }, { error: null, ...(answer ? { me: answer } : {}) });
    }
    this.ports.answered(answer);
  }

  private refuse(error: RemoteError): void {
    if (!this.closed) {
      this.close();
      this.ports.refused(error);
    }
  }

  private commandFailed(error: RemoteError, argv?: string[]): void {
    if (this.closed) {
      return;
    }
    this.report(error, argv && argv.length > 0 ? argv : "cli");
    if (error.kind === "CERTIFICATE") {
      this.step({ type: "TRANSPORT_FAILURE", kind: "CERTIFICATE" }, { error: error.message });
    } else if (this.machine.state === "connected") {
      this.step({ type: "TRANSPORT_FAILURE" });
    } else {
      // It is being asked, or waits for its next try: that answer decides.
      this.machine = { ...this.machine, failureCount: this.machine.failureCount + 1 };
      this.plan();
    }
  }

  private report(error: RemoteError, command: string | string[]): void {
    this.ports.failed({ time: new Date().toISOString(), kind: error.kind, code: error.details?.code || error.kind, command });
  }

  /** Whether the app is in front, and whether the device has a network. Both back: it is asked at once. */
  live(active: boolean, online: boolean): void {
    const back = active && online && !(this.active && this.online);
    const lost = !online && this.online;
    this.active = active;
    this.online = online;
    if (this.closed) {
      return;
    }
    if (lost) {
      this.step({ type: "OFFLINE" });
    } else if (back) {
      void this.check();
    } else {
      this.plan();
    }
  }

  /** The pairing is not used any more: nothing is asked, and nothing goes out through its transport. */
  close(): void {
    this.closed = true;
    clearTimeout(this.timer);
  }
}

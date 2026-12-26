import { createChatsApi } from "../api/chats";
import { RemoteError } from "../api/errors";
import { pair as askToPair, unpair as tellUnpaired, type MeResponse, type Target } from "../api/pairing";
import { normalizeFingerprint } from "../api/tls";
import type { DiagnosticError } from "../features/settings/diagnostics";
import { HEALTH_CHECK_TIMEOUT_MS } from "./health";
import { ComputerLink, type LinkView } from "./link";
import { SeenStore, type Seen } from "./seen";
import { MAX_COMPUTERS, connectionStore, type ConnectionStore, type Kept, type KeptComputer, type Pairing } from "./store";

// Every computer of this device and the one the app is on: the pairings of the store, each with a link of its own. What
// happens to one computer never touches another: a refused token ends the pairing of the computer that refused it, a new
// pairing adds a computer or renews its own, and nothing here ever sends a request of one computer to another one.

/** A computer as the screens know it: without its token and its fingerprint. */
export interface PairedComputer extends Omit<KeptComputer, "pairing" | "fp" | "device"> {
  /** A certificate was compared when it was paired, and every request checks it. */
  pinned: boolean;
  /** null: this device has no key for it (any more), or it cannot be read now (`unread`). */
  link: LinkView | null;
  seen: Seen | null;
  /** Its chats with an agent at work, and those that wait for the person; null when it did not say. */
  work: { working: number; waiting: number } | null;
}

export interface ComputersView {
  /** `unreadable`: the secure store does not answer, so what is paired is not known. */
  phase: "opening" | "ready" | "unreadable";
  computers: readonly PairedComputer[];
  /** The id of the one the app is on; null when there is none. */
  current: string | null;
  /** The id of the one that is tried before the app turns to it. */
  opening: string | null;
  /** The last failures of the computer the app is on: what goes wrong with another one is not said of it. */
  recentErrors: readonly DiagnosticError[];
}

export interface ComputersOptions {
  fetchFn?: typeof fetch | undefined;
  jitter: () => number;
  store?: ConnectionStore;
}

/** Long enough to say "Still working..." first; the person can stop it before. */
const PAIR_TIMEOUT_MS = 30_000;

const FULL = `This device keeps at most ${MAX_COMPUTERS} computers. Forget one of them first.`;
const NOT_KEPT = "The pairing could not be kept on this device. Make a new code and try again.";

const NO_ERRORS: readonly DiagnosticError[] = [];

const dateOf = (text: string | undefined): string => (text !== undefined && !Number.isNaN(Date.parse(text)) ? text : new Date().toISOString());

export class Computers {
  private kept: Kept = { computers: [], current: null };
  private readonly links = new Map<string, ComputerLink>();
  private readonly work = new Map<string, PairedComputer["work"]>();
  private readonly errors = new Map<string, readonly DiagnosticError[]>();
  /** Tokens a computer refused in this run: an answer of the store from just before does not bring one back. */
  private readonly ended = new Set<string>();
  private readonly seen = new SeenStore();
  private readonly store: ConnectionStore;
  private readonly listeners = new Set<() => void>();
  private view: ComputersView = { phase: "opening", computers: [], current: null, opening: null, recentErrors: NO_ERRORS };
  private active = true;
  private online = true;

  constructor(private readonly options: ComputersOptions) {
    this.store = options.store ?? connectionStore;
  }

  readonly snapshot = (): ComputersView => this.view;

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  linkOf(id: string | null): ComputerLink | null {
    return (id !== null && this.links.get(id)) || null;
  }

  private show(part: Partial<ComputersView> = {}): void {
    const computers = this.kept.computers.map(({ pairing: _pairing, fp, device: _device, ...line }) => ({
      ...line,
      pinned: fp !== null,
      link: this.links.get(line.id)?.view ?? null,
      seen: this.seen.of(line.id),
      work: this.links.has(line.id) ? (this.work.get(line.id) ?? null) : null,
    }));
    const view = { ...this.view, computers, ...part };
    this.view = { ...view, recentErrors: this.errors.get(view.current ?? "") ?? NO_ERRORS };
    this.listeners.forEach((told) => told());
  }

  /** What the store holds now: a link for each pairing, a new one where the pairing is another. */
  private take(read: Kept): void {
    const kept = { ...read, computers: read.computers.map((computer) => (computer.pairing && this.ended.has(computer.pairing.token) ? { ...computer, pairing: null } : computer)) };
    this.kept = kept;
    for (const [id, link] of this.links) {
      const now = kept.computers.find((computer) => computer.id === id)?.pairing;
      if (now?.token !== link.pairing.token) {
        link.close();
        this.links.delete(id);
        this.work.delete(id);
      }
    }
    for (const { id, pairing } of kept.computers) {
      if (pairing && !this.links.has(id)) {
        const link = this.linkTo(id, pairing);
        this.links.set(id, link);
        link.live(this.active, this.online);
        void link.check();
      }
    }
  }

  private linkTo(id: string, pairing: Pairing): ComputerLink {
    const link: ComputerLink = new ComputerLink(pairing, {
      fetchFn: this.options.fetchFn,
      jitter: this.options.jitter,
      changed: () => this.show(),
      answered: (answer) => this.answered(id, link, answer),
      refused: (error) => void this.refused(id, link, error),
      failed: (error) => {
        this.errors.set(id, [...(this.errors.get(id) ?? []).slice(-9), error]);
        this.show();
      },
    });
    return link;
  }

  private answered(id: string, link: ComputerLink, answer: MeResponse | null): void {
    const { name, version } = answer?.server ?? link.view.me?.server ?? { name: link.pairing.serverName, version: link.pairing.serverVersion };
    this.seen.keep(id, { at: new Date().toISOString(), name, version });
    if (!answer) {
      return;
    }
    this.show();
    // What works and what waits there, for the list of the computers.
    createChatsApi(link.transport)
      .sessions()
      .then(
        (chats) => ({ working: chats.filter((chat) => chat.work?.state === "working").length, waiting: chats.filter((chat) => chat.work?.state === "waiting").length }),
        () => null,
      )
      .then((work) => {
        if (this.links.get(id) === link) {
          this.work.set(id, work);
          this.show();
        }
      });
  }

  /** The computer ended the pairing of this link. A link that was replaced since says nothing about the new one. */
  private async refused(id: string, link: ComputerLink, error: RemoteError): Promise<void> {
    if (this.links.get(id) !== link) {
      return;
    }
    this.links.delete(id);
    this.work.delete(id);
    this.ended.add(link.pairing.token);
    const at = dateOf(error.details["revoked_at"]);
    this.kept = { ...this.kept, computers: this.kept.computers.map((computer) => (computer.id === id ? { ...computer, pairing: null, revokedAt: at } : computer)) };
    this.show();
    await this.run(() => this.store.revoke(id, link.pairing.token, at)).catch(() => undefined);
  }

  /** One change of the store, and what it left. */
  private async run(change: () => Promise<Kept>): Promise<void> {
    this.take(await change());
    this.show();
  }

  /** Reads what is paired. Nothing is asked of the person while that is not known. */
  async start(): Promise<void> {
    if (this.view.phase !== "ready") {
      this.show({ phase: "opening" });
    }
    try {
      const [kept] = await Promise.all([this.store.open(), this.seen.load()]);
      const usable = kept.computers.filter((computer) => computer.pairing);
      // The app does not start on a computer that ended its pairing while another one is there.
      const current = kept.computers.find((computer) => computer.id === kept.current);
      this.take({ ...kept, current: current && !current.pairing && !current.unread && usable[0] ? usable[0].id : kept.current });
      this.show({ phase: "ready", current: this.kept.current });
    } catch {
      // What was read before still works.
      if (this.links.size === 0) {
        this.show({ phase: "unreadable" });
      }
    }
  }

  /** The app came to the front or left it; the device got a network or lost it. */
  live(active: boolean, online: boolean): void {
    const back = active && !this.active;
    this.active = active;
    this.online = online;
    if (back && (this.view.phase === "unreadable" || this.view.computers.some((computer) => computer.unread))) {
      void this.start();
    }
    this.links.forEach((link) => link.live(active, online));
  }

  check(id: string | null): Promise<void> {
    return this.linkOf(id)?.check() ?? Promise.resolve();
  }

  /** Tries a computer and turns the app to it, however it was found. A later call takes over. */
  async open(id: string): Promise<void> {
    if (!this.kept.computers.some((computer) => computer.id === id)) {
      return;
    }
    this.show({ opening: id });
    await this.linkOf(id)?.check(HEALTH_CHECK_TIMEOUT_MS);
    if (this.view.opening !== id) {
      return;
    }
    this.show({ opening: null, ...(this.has(id) ? { current: id } : {}) });
    if (this.has(id)) {
      await this.run(() => this.store.select(id)).catch(() => undefined);
    }
  }

  private has(id: string): boolean {
    return this.kept.computers.some((computer) => computer.id === id);
  }

  /** The paired computer that an address means, before anything is sent to it. */
  known(target: Target & { name?: string | null }): string | null {
    return this.store.idOf({ ...target, serverName: target.name ?? "" });
  }

  /** Pairs with a computer and answers its id and its name. Every other computer stays as it is; one that is paired again gets the new
   * pairing in its own line once it is kept, and only then is told that the one before is not used any more. `signal` stops
   * the wait for its answer; what it has answered is kept. */
  async pair(target: Target, code: string, deviceName: string, platform: "ios" | "android", signal?: AbortSignal): Promise<{ id: string; name: string }> {
    if (!this.store.hasRoom({ ...target, serverName: "" })) {
      throw new RemoteError("SERVER", FULL);
    }
    const answer = await askToPair(target, code, deviceName, platform, { fetchFn: this.options.fetchFn, signal, timeoutMs: PAIR_TIMEOUT_MS });
    const pairing: Pairing = {
      scheme: target.scheme,
      host: target.host,
      port: target.port,
      fp: target.scheme === "https" && target.fp ? (normalizeFingerprint(target.fp) ?? undefined) : undefined,
      token: answer.token,
      deviceId: answer.device_id,
      deviceName: deviceName.trim(),
      serverName: answer.server.name,
      serverVersion: answer.server.version,
      homeLabel: answer.server.home_label,
      pairedAt: new Date().toISOString(),
    };
    const { kept, id, replaced } = await this.store.add(pairing).catch(() => {
      throw new RemoteError("SERVER", NOT_KEPT);
    });
    this.take(kept);
    // With nothing usable open the app goes to the computer that was just paired.
    const open = this.linkOf(this.view.current) ? this.view.current : id;
    this.show({ current: open });
    if (replaced) {
      void tellUnpaired(replaced, { timeoutMs: HEALTH_CHECK_TIMEOUT_MS, fetchFn: this.options.fetchFn });
    }
    if (open !== kept.current) {
      await this.run(() => this.store.select(open!)).catch(() => undefined);
    }
    return { id, name: kept.computers.find((computer) => computer.id === id)?.name ?? pairing.serverName };
  }

  /** Forgets a pairing on this device, then tells that computer when it answers. Throws when the device could not forget it. */
  async forget(id: string): Promise<void> {
    const { kept, pairing } = await this.store.forget(id).catch(() => {
      throw new RemoteError("SERVER", "The pairing could not be removed from this device.");
    });
    this.take(kept);
    this.seen.drop(id);
    this.errors.delete(id);
    this.show(this.view.current === id ? { current: kept.current } : {});
    if (pairing) {
      void tellUnpaired(pairing, { timeoutMs: HEALTH_CHECK_TIMEOUT_MS, fetchFn: this.options.fetchFn });
    }
  }

  /** What this device calls a computer; the computer keeps its own name. */
  async rename(id: string, name: string): Promise<void> {
    await this.run(() => this.store.rename(id, name)).catch(() => {
      throw new RemoteError("SERVER", "The name could not be kept on this device.");
    });
  }

  /** The app is gone: nothing is asked any more. */
  close(): void {
    this.links.forEach((link) => link.close());
    this.links.clear();
  }
}

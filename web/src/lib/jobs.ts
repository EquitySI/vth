import { pbtStream } from "./pbt";
import {
  buildBacktestArgs,
  buildOptimizeArgs,
  buildCheckArgs,
  buildDataFetchArgs,
  buildDataRefreshArgs,
} from "./args";
import type { JobKind, JobState, PbtEvent } from "./types.gen";

interface ActiveJob {
  state: JobState;
  cancelProcess: () => void;
  listeners: Set<(evt: PbtEvent) => void>;
}

class JobRegistry {
  private jobs = new Map<string, ActiveJob>();
  private queue: string[] = [];
  private runningCount = 0;
  private readonly MAX_CONCURRENT = 2;

  public createJob(kind: JobKind, request: any): JobState {
    // Rule: Only one data job per dataset name
    if (kind === "data_fetch" || kind === "data_refresh") {
      const targetName = request.name;
      for (const j of this.jobs.values()) {
        if (
          (j.state.kind === "data_fetch" || j.state.kind === "data_refresh") &&
          (j.state.status === "queued" || j.state.status === "running")
        ) {
          if ((j.state as any).targetName === targetName) {
            throw new Error(`A data job for dataset '${targetName}' is already in progress.`);
          }
        }
      }
    }

    let commandArgs: string[] = [];
    switch (kind) {
      case "backtest":
        commandArgs = buildBacktestArgs(request);
        break;
      case "optimize":
        commandArgs = buildOptimizeArgs(request);
        break;
      case "check":
        commandArgs = buildCheckArgs(request);
        break;
      case "data_fetch":
        commandArgs = buildDataFetchArgs(request);
        break;
      case "data_refresh":
        commandArgs = buildDataRefreshArgs(request);
        break;
      default:
        throw new Error(`Unsupported job kind: ${kind}`);
    }

    const id = Math.random().toString(16).substring(2, 10);
    const state: JobState = {
      id,
      kind,
      command: commandArgs,
      status: "queued",
      createdAt: new Date().toISOString(),
      percent: 0,
      events: [],
    };
    if (request.name) {
      (state as any).targetName = request.name;
    }

    this.jobs.set(id, {
      state,
      cancelProcess: () => {},
      listeners: new Set(),
    });

    this.queue.push(id);
    this.processQueue();

    return state;
  }

  public getJob(id: string): JobState | null {
    return this.jobs.get(id)?.state || null;
  }

  public listJobs(): JobState[] {
    return Array.from(this.jobs.values()).map((j) => j.state);
  }

  public cancelJob(id: string): boolean {
    const job = this.jobs.get(id);
    if (!job) return false;

    if (job.state.status === "queued") {
      job.state.status = "cancelled";
      job.state.finishedAt = new Date().toISOString();
      const idx = this.queue.indexOf(id);
      if (idx !== -1) this.queue.splice(idx, 1);
      return true;
    }

    if (job.state.status === "running") {
      job.state.status = "cancelled";
      job.state.finishedAt = new Date().toISOString();
      job.cancelProcess();
      return true;
    }

    return false;
  }

  public subscribe(id: string, listener: (evt: PbtEvent) => void): () => void {
    const job = this.jobs.get(id);
    if (!job) return () => {};

    // Replay existing events to late connector
    for (const evt of job.state.events) {
      listener(evt);
    }

    job.listeners.add(listener);
    return () => {
      job.listeners.delete(listener);
    };
  }

  private processQueue() {
    while (this.runningCount < this.MAX_CONCURRENT && this.queue.length > 0) {
      const nextId = this.queue.shift();
      if (!nextId) break;
      const job = this.jobs.get(nextId);
      if (job && job.state.status === "queued") {
        this.startJob(job);
      }
    }
  }

  private async startJob(job: ActiveJob) {
    this.runningCount++;
    job.state.status = "running";
    job.state.startedAt = new Date().toISOString();

    const { events, cancel } = pbtStream(job.state.command);
    job.cancelProcess = cancel;

    try {
      for await (const evt of events) {
        job.state.events.push(evt);

        if (evt.event === "progress") {
          job.state.percent = evt.percent;
          if (evt.label) job.state.label = evt.label;
        } else if (evt.event === "result") {
          job.state.status = "completed";
          job.state.percent = 100;
          job.state.result = evt.data;
          job.state.finishedAt = new Date().toISOString();
        } else if (evt.event === "cancelled") {
          job.state.status = "cancelled";
          job.state.finishedAt = new Date().toISOString();
        } else if (evt.event === "error") {
          job.state.status = "failed";
          job.state.error = evt.error;
          job.state.finishedAt = new Date().toISOString();
        }

        // Notify active subscribers
        for (const listener of job.listeners) {
          listener(evt);
        }
      }
    } catch (err: any) {
      job.state.status = "failed";
      job.state.error = { code: "EXEC_ERROR", message: err.message };
      job.state.finishedAt = new Date().toISOString();
    } finally {
      this.runningCount--;
      if (job.state.status === "running") {
        job.state.status = "completed";
        job.state.finishedAt = new Date().toISOString();
      }
      this.processQueue();
    }
  }
}

// Global singleton instance for Next.js dev & prod
const globalForJobs = globalThis as unknown as { jobRegistry?: JobRegistry };
export const jobs = globalForJobs.jobRegistry || new JobRegistry();
if (process.env.NODE_ENV !== "production") {
  globalForJobs.jobRegistry = jobs;
}

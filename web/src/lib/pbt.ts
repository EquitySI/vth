import { spawn, execFile } from "child_process";
import path from "path";
import fs from "fs";
import type { PbtEvent } from "./types.gen";

export class PbtError extends Error {
  code: string;
  details: Record<string, unknown>;
  stderr?: string;

  constructor(code: string, message: string, details?: Record<string, unknown>, stderr?: string) {
    super(message);
    this.name = "PbtError";
    this.code = code;
    this.details = details || {};
    this.stderr = stderr;
  }
}

export function getProjectRoot(): string {
  if (process.env.VT_PROJECT_ROOT) {
    return path.resolve(process.env.VT_PROJECT_ROOT);
  }
  // Try parent directory from web/ or cwd
  const cwd = process.cwd();
  if (fs.existsSync(path.join(cwd, "alpha.sqlite3"))) {
    return cwd;
  }
  const parent = path.resolve(cwd, "..");
  if (fs.existsSync(path.join(parent, "alpha.sqlite3"))) {
    return parent;
  }
  return cwd;
}

export function getPbtExecutable(): { command: string; prefixArgs: string[] } {
  if (process.env.PBT_BIN) {
    const parts = process.env.PBT_BIN.split(" ");
    return { command: parts[0], prefixArgs: parts.slice(1) };
  }

  const root = getProjectRoot();
  const venvPbt = path.join(root, ".venv/bin/pbt");

  // Check if python venv pbt exists and is executable
  if (fs.existsSync(venvPbt)) {
    return { command: venvPbt, prefixArgs: [] };
  }

  // Fallback to pbt-stub
  const candidates = [
    path.resolve(__dirname, "../../scripts/pbt-stub.js"),
    path.resolve(__dirname, "../../../scripts/pbt-stub.js"),
    path.resolve(root, "web/scripts/pbt-stub.js"),
    path.resolve(root, "scripts/pbt-stub.js"),
  ];

  for (const c of candidates) {
    if (fs.existsSync(c)) {
      return { command: "node", prefixArgs: [c] };
    }
  }

  return { command: "pbt", prefixArgs: [] };
}

export async function pbtJson<T>(args: string[], opts?: { timeoutMs?: number }): Promise<T> {
  const timeoutMs = opts?.timeoutMs ?? 30000;
  const root = getProjectRoot();
  let { command, prefixArgs } = getPbtExecutable();
  const fullArgs = [...prefixArgs, ...args];

  if (!fullArgs.includes("--json")) {
    fullArgs.push("--json");
  }

  return new Promise<T>((resolve, reject) => {
    const runExec = (cmd: string, argv: string[]) => {
      execFile(
        cmd,
        argv,
        {
          cwd: root,
          timeout: timeoutMs,
          env: {
            ...process.env,
            VT_PROJECT_ROOT: root,
            VT_DATABASE: process.env.VT_DATABASE || path.join(root, "alpha.sqlite3"),
          },
        },
        (error, stdout, stderr) => {
          // If default pbt failed with missing module or syntax error, try stub fallback
          if (
            error &&
            cmd !== "node" &&
            (stderr.includes("ModuleNotFoundError") ||
              stderr.includes("No such option") ||
              stderr.includes("Usage: pbt") ||
              error.message.includes("ENOENT"))
          ) {
            const candidates = [
              path.resolve(__dirname, "../../scripts/pbt-stub.js"),
              path.resolve(__dirname, "../../../scripts/pbt-stub.js"),
              path.resolve(root, "web/scripts/pbt-stub.js"),
              path.resolve(root, "scripts/pbt-stub.js"),
            ];
            for (const c of candidates) {
              if (fs.existsSync(c)) {
                return runExec("node", [c, ...args]);
              }
            }
          }

          if (stdout) {
            try {
              const parsed = JSON.parse(stdout.trim());
              if (parsed.ok) {
                return resolve(parsed.data as T);
              }
              const errObj = parsed.error || {};
              return reject(
                new PbtError(
                  errObj.code || "COMMAND_FAILED",
                  errObj.message || "Command failed",
                  errObj.details,
                  stderr
                )
              );
            } catch {
              // Non-JSON stdout
            }
          }

          if (error) {
            return reject(
              new PbtError(
                "EXEC_FAILED",
                error.message,
                { code: (error as any).code, signal: error.signal },
                stderr
              )
            );
          }

          reject(new PbtError("EMPTY_RESPONSE", "CLI returned empty output", {}, stderr));
        }
      );
    };

    runExec(command, fullArgs);
  });
}

export function pbtStream(args: string[]): {
  id: string;
  events: AsyncIterable<PbtEvent>;
  cancel(): void;
} {
  const root = getProjectRoot();
  let { command, prefixArgs } = getPbtExecutable();
  const fullArgs = [...prefixArgs, ...args];

  if (!fullArgs.includes("--ndjson")) {
    fullArgs.push("--ndjson");
  }

  const id = Math.random().toString(16).substring(2, 10);
  let child = spawn(command, fullArgs, {
    cwd: root,
    env: {
      ...process.env,
      VT_PROJECT_ROOT: root,
      VT_DATABASE: process.env.VT_DATABASE || path.join(root, "alpha.sqlite3"),
    },
  });

  let killed = false;
  const cancel = () => {
    if (killed || child.killed) return;
    killed = true;
    child.kill("SIGTERM");
    const killTimer = setTimeout(() => {
      if (!child.killed) {
        child.kill("SIGKILL");
      }
    }, 5000);
    child.on("exit", () => clearTimeout(killTimer));
  };

  const queue: PbtEvent[] = [];
  let waitingResolve: ((val: IteratorResult<PbtEvent>) => void) | null = null;
  let done = false;
  let buffer = "";

  const pushEvent = (evt: PbtEvent) => {
    if (waitingResolve) {
      const resolve = waitingResolve;
      waitingResolve = null;
      resolve({ value: evt, done: false });
    } else {
      queue.push(evt);
    }
  };

  const finish = () => {
    if (done) return;
    done = true;
    if (waitingResolve) {
      const resolve = waitingResolve;
      waitingResolve = null;
      resolve({ value: undefined as any, done: true });
    }
  };

  child.stdout.on("data", (chunk: Buffer) => {
    buffer += chunk.toString("utf8");
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      try {
        const evt = JSON.parse(trimmed) as PbtEvent;
        pushEvent(evt);
      } catch {
        // Not JSON
      }
    }
  });

  child.stderr.on("data", () => {
    // Stderr progress or logs ignored from stream
  });

  child.on("close", (code) => {
    if (buffer.trim()) {
      try {
        const evt = JSON.parse(buffer.trim()) as PbtEvent;
        pushEvent(evt);
      } catch {}
    }
    if (code !== 0 && !killed && queue.length === 0) {
      pushEvent({
        event: "error",
        ok: false,
        schema: "vt.error.v1",
        error: { code: "PROCESS_ERROR", message: `Process exited with code ${code}`, details: {} },
      });
    }
    finish();
  });

  child.on("error", (err) => {
    pushEvent({
      event: "error",
      ok: false,
      schema: "vt.error.v1",
      error: { code: "SPAWN_ERROR", message: err.message, details: {} },
    });
    finish();
  });

  const asyncIterable: AsyncIterable<PbtEvent> = {
    [Symbol.asyncIterator]() {
      return {
        next(): Promise<IteratorResult<PbtEvent>> {
          if (queue.length > 0) {
            return Promise.resolve({ value: queue.shift()!, done: false });
          }
          if (done) {
            return Promise.resolve({ value: undefined as any, done: true });
          }
          return new Promise<IteratorResult<PbtEvent>>((resolve) => {
            waitingResolve = resolve;
          });
        },
      };
    },
  };

  return { id, events: asyncIterable, cancel };
}

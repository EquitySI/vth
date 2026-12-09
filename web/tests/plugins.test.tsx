/// <reference types="node" />
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { spawnSync } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import {
  checkCli, checkCommit, checkFolder, checkUrl, COMMIT_RULE, HOST_LABEL_RULE, PATH_SPECIAL, pluginCommand, URL_RULE,
  type CommandSource, type PluginItem, type PluginList,
} from "../src/api/plugins";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { Plugins } from "../src/pages/Plugins";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ cli: "/usr/bin/vth" })),
}));

const ROOT = resolve(__dirname, "../..");
const SHA = "0123456789abcdef0123456789abcdef01234567";
const SHA2 = "fedcba9876543210fedcba9876543210fedcba98";
const CLI = "/home/u/.venv/bin/vth";

// ---------------------------------------------------------------------- the fake vth

const item = (over: Partial<PluginItem>): PluginItem => ({
  name: "vector-trading-connectors",
  kind: "connectors",
  group: "vector_trading.connectors",
  package: "vector_trading_connectors",
  installed: false,
  version: null,
  source: null,
  status: "not_installed",
  error: null,
  provides: [],
  ...over,
});

const LIST: PluginList = {
  install_mode: "pip_wheel",
  changes: "terminal",
  cli: CLI,
  items: [
    item({
      installed: true,
      version: "0.3.1",
      source: { kind: "git", url: "https://git.example.com/acme/vector-trading-connectors", commit: SHA },
      status: "ok",
      provides: ["binance:LIVE", "okx:LIVE"],
    }),
    item({
      name: "vector-trading-exec",
      kind: "execution",
      group: "vector_trading.execution",
      package: "vector_trading_exec",
    }),
  ],
};

interface Fake {
  runs: string[][];
  streams: string[][];
}

function fake(answer: () => Envelope): Fake {
  const seen: Fake = { runs: [], streams: [] };
  const transport: Transport = {
    async run(argv) {
      seen.runs.push(argv);
      if (argv[0] === "plugins" && argv[1] === "list") return answer();
      if (argv[0] === "version") return { ok: true, schema: "vt.version.v1", data: { version: "0.2.0", engine: "x", python: "3" } };
      return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
    },
    stream(argv) {
      seen.streams.push(argv);
      return { cancel() {}, done: Promise.resolve({ ok: false, schema: "vt.error.v1" }) };
    },
  };
  setTransport(transport);
  return seen;
}

const listed = (data: PluginList): Envelope => ({ ok: true, schema: "vt.plugins.list.v1", data });

const fetchSpy = vi.fn(async () => { throw new Error("network is off in tests"); });
const writeText = vi.fn(async (_text: string) => undefined);

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal("fetch", fetchSpy);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
});

afterEach(() => {
  setTransport(null);
  vi.unstubAllGlobals();
  vi.useRealTimers();
  fetchSpy.mockClear();
  writeText.mockClear();
});

const page = () => render(<I18nProvider><Plugins /></I18nProvider>);
const card = (name: string) => within(screen.getByRole("region", { name }));

// ---------------------------------------------------------------------- the command builder

describe("pluginCommand", () => {
  it("single-quotes every value and starts with cli", () => {
    expect(pluginCommand(CLI, "install", "vector-trading-exec", { url: "https://git.example.com/acme/exec/", commit: SHA })).toBe(
      `'${CLI}' plugins install 'vector-trading-exec' --url 'https://git.example.com/acme/exec' --commit '${SHA}'`,
    );
    expect(pluginCommand("vth", "install", "vector-trading-exec", { url: "https://git.example.com/acme/exec", commit: "" })).toBe(
      "'vth' plugins install 'vector-trading-exec' --url 'https://git.example.com/acme/exec'",
    );
    expect(pluginCommand(CLI, "install", "vector-trading-exec", { path: "/home/u/src/exec/" })).toBe(
      `'${CLI}' plugins install 'vector-trading-exec' --path '/home/u/src/exec'`,
    );
    expect(pluginCommand(CLI, "update", "vector-trading-exec", { commit: SHA })).toBe(`'${CLI}' plugins update 'vector-trading-exec' --commit '${SHA}'`);
    expect(pluginCommand(CLI, "update", "vector-trading-exec", null)).toBe(`'${CLI}' plugins update 'vector-trading-exec'`);
    expect(pluginCommand(CLI, "remove", "vector-trading-exec", null)).toBe(`'${CLI}' plugins remove 'vector-trading-exec'`);
  });

  it("refuses a quote, a newline, an http:// or user@ URL, and a short commit", () => {
    const install = (source: CommandSource) => pluginCommand(CLI, "install", "vector-trading-exec", source);
    expect(install({ url: "https://h.example/o/r'" })).toBeNull();
    expect(install({ url: "https://h.example/o/r\n" })).toBeNull();
    expect(install({ url: "http://h.example/o/r" })).toBeNull();
    expect(install({ url: "https://user@h.example/o/r" })).toBeNull();
    expect(install({ url: "https://user:pw@h.example/o/r" })).toBeNull();
    expect(install({ url: "https://h.example/o/r", commit: SHA.slice(0, 12) })).toBeNull();
    expect(install({ path: "/home/u/it's" })).toBeNull();
    expect(install({ path: "/home/u/a\nb" })).toBeNull();
    expect(pluginCommand("/opt/it's/vth", "remove", "vector-trading-exec", null)).toBeNull();
    expect(pluginCommand(CLI, "remove", "vector-trading-exec'", null)).toBeNull();
  });

  it("refuses a source that does not fit the action", () => {
    expect(pluginCommand(CLI, "install", "vector-trading-exec", null)).toBeNull();
    expect(pluginCommand(CLI, "install", "vector-trading-exec", { commit: SHA })).toBeNull();
    expect(pluginCommand(CLI, "install", "vector-trading-exec", { path: "/src/exec", commit: SHA } as CommandSource)).toBeNull();
    expect(pluginCommand(CLI, "update", "vector-trading-exec", { url: "https://h.example/o/r" })).toBeNull();
    expect(pluginCommand(CLI, "update", "vector-trading-exec", { path: "/src/exec" })).toBeNull();
    expect(pluginCommand(CLI, "remove", "vector-trading-exec", { commit: SHA })).toBeNull();
  });

  // Every value, every kind of hostile character: none reaches a command.
  const HOSTILE = [
    "'", '"', "\n", "\r", "\t", "\0", "\x1b[2K", "\x7f", "\\", "!", "`id`", "$(id)", "${IFS}", ";", "&", "|", "<", ">",
    " ", "#", "@", "?x", "*",
    "\u202e", "\u2066", "\u200b", "\u200d", "\u2060", "\ufeff", "\u00a0", "\u2028", "\u0085", "\u0430", "\uff0f", "\u2215", "\u0338",
  ];
  // Inside single quotes these are plain text in sh, bash, zsh, fish and csh; the shell test below
  // runs them. Spec 37's folder rule accepts them too.
  const LITERAL_IN_A_FOLDER = new Set(['"', "`id`", "$(id)", "${IFS}", "&", "|", "<", ">", " ", "?x", "*"]);
  const LITERAL_IN_CLI = new Set([...LITERAL_IN_A_FOLDER, ";", "#", "@"]);

  it.each(HOSTILE)("refuses %j in the URL, the commit and the name", (bad) => {
    for (const url of [`https://h.example/o/r${bad}`, `https://h${bad}.example/o/r`, `https://h.example/o${bad}/r`, `${bad}https://h.example/o/r`]) {
      expect(pluginCommand(CLI, "install", "vector-trading-exec", { url }), url).toBeNull();
    }
    for (const commit of [`${SHA}${bad}`, `${bad}${SHA}`, `${SHA.slice(0, 39)}${bad}`]) {
      expect(pluginCommand(CLI, "install", "vector-trading-exec", { url: "https://h.example/o/r", commit }), commit).toBeNull();
      expect(pluginCommand(CLI, "update", "vector-trading-exec", { commit }), commit).toBeNull();
    }
    for (const name of [`vector-trading-exec${bad}`, `${bad}vector-trading-exec`]) {
      expect(pluginCommand(CLI, "remove", name, null), name).toBeNull();
    }
  });

  it.each(HOSTILE.filter((bad) => !LITERAL_IN_A_FOLDER.has(bad)))("refuses %j in a folder", (bad) => {
    for (const path of [`/home/u/src${bad}`, `/home/u${bad}/src`]) {
      expect(pluginCommand(CLI, "install", "vector-trading-exec", { path }), path).toBeNull();
    }
  });

  it.each(HOSTILE.filter((bad) => !LITERAL_IN_CLI.has(bad)))("refuses %j in the path of vth", (bad) => {
    expect(pluginCommand(`/home/u${bad}/bin/vth`, "remove", "vector-trading-exec", null)).toBeNull();
  });

  it("puts no value where vth could read it as an option", () => {
    expect(pluginCommand(CLI, "remove", "-h", null)).toBeNull();
    expect(pluginCommand(CLI, "remove", "--url=https://h.example/o/r", null)).toBeNull();
    expect(pluginCommand("-vth", "remove", "vector-trading-exec", null)).toBeNull();
    expect(pluginCommand("--help", "remove", "vector-trading-exec", null)).toBeNull();
    expect(pluginCommand(CLI, "install", "vector-trading-exec", { url: "--commit" })).toBeNull();
    expect(pluginCommand(CLI, "install", "vector-trading-exec", { path: "-rf" })).toBeNull();
    expect(pluginCommand(CLI, "install", "vector-trading-exec", { path: "--path=/x" })).toBeNull();
    expect(pluginCommand(CLI, "update", "vector-trading-exec", { commit: "--help" })).toBeNull();
  });

  it("takes only vth or an absolute path ending in /vth as cli", () => {
    expect(checkCli("vth")).toBe("vth");
    expect(checkCli("/usr/local/bin/vth")).toBe("/usr/local/bin/vth");
    for (const bad of ["", "bin/vth", "./vth", "~/bin/vth", "/usr/bin/python3", "C:\\vth\\vth.exe", "/bin/vth.exe", "VTH"]) {
      expect(checkCli(bad), bad).toBeNull();
    }
  });

  it("takes only an absolute folder without . or .. parts", () => {
    expect(checkFolder("/")).toBe("/");
    for (const bad of ["", "src/exec", "./exec", "~/src/exec", "/a/../b", "/a/./b", "//a", "/a//b", "/a/.."]) {
      expect(checkFolder(bad), bad).toBeNull();
    }
  });
});

// ---------------------------------------------------------------------- the same rules as Spec 37's code

describe("the TypeScript rules agree with plugin_sources.py", () => {
  const sources = readFileSync(join(ROOT, "vector_trading/services/plugin_sources.py"), "utf8");
  const pyRegex = (name: string) => {
    const found = sources.match(new RegExp(`^${name} = re\\.compile\\(r"(.*)"\\)$`, "m"));
    if (!found) throw new Error(`${name} not found in plugin_sources.py`);
    return found[1];
  };
  const tsRegex = (rule: RegExp, anchored: boolean) => {
    const body = rule.source.replaceAll("\\/", "/");
    return anchored ? body.slice(1, -1) : body;
  };

  it("uses the same regexes", () => {
    expect(tsRegex(URL_RULE, true)).toBe(pyRegex("_URL"));
    expect(tsRegex(HOST_LABEL_RULE, true)).toBe(pyRegex("_HOST_LABEL"));
    expect(tsRegex(COMMIT_RULE, true)).toBe(pyRegex("_COMMIT"));
    expect(tsRegex(PATH_SPECIAL, false)).toBe(pyRegex("_PATH_SPECIAL"));
    expect(sources).toMatch(/if len\(url\) > 2048 or not _URL\.fullmatch\(url\):/);
  });

  // [kind, value, TypeScript accepts, Python accepts]. Folder values are under a temp folder
  // that exists; the TypeScript rule is stricter there (see SHELL_SAFE in api/plugins.ts).
  type Row = ["url" | "commit" | "folder", string, boolean, boolean];
  const TABLE: Row[] = [
    ["url", "https://github.com/acme/vector-trading-exec", true, true],
    ["url", "https://github.com/acme/vector-trading-exec/", true, true],
    ["url", "https://git.example.com:8443/a/b.git", true, true],
    ["url", "https://h/o_r.e~p-o", true, true],
    ["url", "https://xn--80ak6aa92e.com/o/r", true, true],
    ["url", "http://github.com/acme/r", false, false],
    ["url", "ssh://git@github.com/acme/r", false, false],
    ["url", "git@github.com:acme/r", false, false],
    ["url", "https://u:p@github.com/acme/r", false, false],
    ["url", "https://u@github.com/acme/r", false, false],
    ["url", "https://github.com/acme/r?x=1", false, false],
    ["url", "https://github.com/acme/r#x", false, false],
    ["url", "https://github.com/acme/r x", false, false],
    ["url", "https://github.com/acme/r;id", false, false],
    ["url", "https://github.com/acme/../r", false, false],
    ["url", "https://github.com/acme/./r", false, false],
    ["url", "https://github.com", false, false],
    ["url", "https://github.com/", false, false],
    ["url", "https://github.com//r", false, false],
    ["url", "https://.github.com/r", false, false],
    ["url", "https://github..com/r", false, false],
    ["url", "https://-github.com/r", false, false],
    ["url", "https://github-.com/r", false, false],
    ["url", "https://github.com:/r", false, false],
    ["url", "https://github.com:123456/r", false, false],
    ["url", "HTTPS://github.com/acme/r", false, false],
    ["url", "https://github.com/acme/r\n", false, false],
    ["url", "https://github.com/acme/r'", false, false],
    ["url", "https://github.com/acme/$(id)", false, false],
    ["url", "https://githu\u0431.com/acme/r", false, false],
    ["url", "https://github.com/acme/r\u202e", false, false],
    ["url", "https://github.com/acme/r\u200b", false, false],
    ["url", "https://github.com\uff0facme/r", false, false],
    ["url", `https://h/${"a".repeat(2040)}`, false, false],
    ["url", `https://h/${"a".repeat(2038)}`, true, true],
    ["commit", SHA, true, true],
    ["commit", SHA.toUpperCase(), false, false],
    ["commit", SHA.slice(0, 39), false, false],
    ["commit", `${SHA}0`, false, false],
    ["commit", `${SHA}\n`, false, false],
    ["commit", `-${SHA.slice(1)}`, false, false],
    ["commit", "g".repeat(40), false, false],
    ["commit", `${SHA.slice(0, 39)}\u0430`, false, false],
    ["folder", "{tmp}/exec", true, true],
    ["folder", "{tmp}/exec/", true, true],
    ["folder", "{tmp}/a b", true, true],
    ["folder", "{tmp}/$(touch pwned) `id` & | < > * ? \"q\" ~ %", true, true],
    ["folder", "{tmp}/a;b", false, false],
    ["folder", "{tmp}/a[b]", false, false],
    ["folder", "{tmp}/a#b", false, false],
    ["folder", "{tmp}/a@b", false, false],
    ["folder", "{tmp}/a\tb", false, false],
    ["folder", "{tmp}/a\x1bb", false, false],
    ["folder", "{tmp}/a\x7fb", false, false],
    ["folder", "{tmp}/missing", true, false],
    ["folder", "{tmp}/it's", false, true],
    ["folder", "{tmp}/a\\b", false, true],
    ["folder", "{tmp}/a!b", false, true],
    ["folder", "{tmp}/a\u202eb", false, true],
    ["folder", "{tmp}/a\u200bb", false, true],
    ["folder", "{tmp}/ngu\u1eddi", false, true],
    ["folder", "{tmp}/exec/../exec", false, true],
    ["folder", "exec", false, true],
  ];

  let tmp = "";
  beforeAll(() => {
    tmp = mkdtempSync(join(tmpdir(), "vth-plugin-rules-"));
    for (const [kind, value, , py] of TABLE) {
      if (kind === "folder" && py) mkdirSync(join(tmp, value.startsWith("{tmp}/") ? value.slice(6) : value), { recursive: true });
    }
  });
  afterAll(() => rmSync(tmp, { recursive: true, force: true }));

  const PY = String.raw`
import importlib.util, json, os, sys, types
package = types.ModuleType("vector_trading")
package.__path__ = []
errors = types.ModuleType("vector_trading.errors")
class ConfigError(Exception): pass
class DataError(Exception): pass
errors.ConfigError, errors.DataError = ConfigError, DataError
sys.modules["vector_trading"], sys.modules["vector_trading.errors"] = package, errors
spec = importlib.util.spec_from_file_location("plugin_sources", sys.argv[1])
rules = importlib.util.module_from_spec(spec)
sys.modules["plugin_sources"] = rules
spec.loader.exec_module(rules)
checks = {"url": rules._check_url, "commit": rules._check_commit, "folder": rules._check_folder}
answers = []
for kind, value in json.load(sys.stdin):
    try:
        answers.append(str(checks[kind](value)))
    except ConfigError:
        answers.append(None)
print(json.dumps(answers))
`;

  it("agrees on a shared table of accepted and refused inputs", () => {
    const rows = TABLE.map(([kind, value, ts, py]) => [kind, value.replace("{tmp}", tmp), ts, py] as Row);
    const done = spawnSync("python3", ["-I", "-c", PY, join(ROOT, "vector_trading/services/plugin_sources.py")], {
      cwd: tmp,
      input: JSON.stringify(rows.map(([kind, value]) => [kind, value])),
      encoding: "utf8",
    });
    expect(done.stderr).toBe("");
    expect(done.status).toBe(0);
    const python = JSON.parse(done.stdout) as (string | null)[];
    const check = { url: checkUrl, commit: checkCommit, folder: checkFolder };
    rows.forEach(([kind, value, ts, py], index) => {
      const label = `${kind} ${JSON.stringify(value)}`;
      const ours = check[kind](value);
      expect(ours !== null, `TypeScript, ${label}`).toBe(ts);
      expect(python[index] !== null, `Python, ${label}`).toBe(py);
      // the TypeScript rule never accepts what Spec 37 refuses, and both mean the same value
      if (ours !== null && kind !== "folder") expect(python[index], label).toBe(ours);
      if (ours !== null && py) expect(python[index], label).toBe(ours);
      if (kind !== "folder") expect(ts, label).toBe(py);
    });
  });
});

// ---------------------------------------------------------------------- a real shell

describe("in a real shell each value arrives as exactly one argument", () => {
  // A stand-in for vth that prints its argument count and its arguments, one per line.
  let tmp = "";
  let program = "";
  let folder = "";
  const shells = ["sh", "bash"];
  beforeAll(() => {
    tmp = mkdtempSync(join(tmpdir(), "vth-plugin-shell-"));
    const bin = join(tmp, "bin $(touch pwned1) `touch pwned2` ; & | < > * ? {a,b} \"q\" ~ % # @");
    mkdirSync(bin);
    program = join(bin, "vth");
    writeFileSync(program, "#!/bin/sh\nprintf '%s\\n' \"$#\"\nprintf '%s\\n' \"$@\"\n");
    chmodSync(program, 0o755);
    folder = join(tmp, "src $(touch pwned3) `touch pwned4` & | < > * ? {a,b} \"q\" ~ % ${HOME}");
    mkdirSync(folder);
  });
  afterAll(() => rmSync(tmp, { recursive: true, force: true }));

  const argvOf = (shell: string, command: string, env: NodeJS.ProcessEnv = process.env) => {
    const done = spawnSync(shell, ["-c", command], { cwd: tmp, encoding: "utf8", env });
    expect(done.stderr).toBe("");
    expect(done.status).toBe(0);
    const [count, ...args] = done.stdout.replace(/\n$/, "").split("\n");
    expect(Number(count)).toBe(args.length);
    return args;
  };

  it.each(shells)("%s", (shell) => {
    const url = "https://git.example.com:8443/a.b/c_d~e-f/";
    const cases: [CommandSource, string, string[]][] = [
      [{ url, commit: SHA }, "install", ["--url", url.slice(0, -1), "--commit", SHA]],
      [{ url, commit: "" }, "install", ["--url", url.slice(0, -1)]],
      [{ path: folder }, "install", ["--path", folder]],
      [{ commit: SHA2 }, "update", ["--commit", SHA2]],
      [null, "update", []],
      [null, "remove", []],
    ];
    for (const [source, action, rest] of cases) {
      const command = pluginCommand(program, action as "install", "vector-trading-exec", source);
      expect(command).not.toBeNull();
      expect(argvOf(shell, command!)).toEqual(["plugins", action, "vector-trading-exec", ...rest]);
    }
    const bare = pluginCommand("vth", "remove", "vector-trading-exec", null)!;
    const path = `${join(program, "..")}:${process.env.PATH ?? ""}`;
    expect(argvOf(shell, bare, { ...process.env, PATH: path })).toEqual(["plugins", "remove", "vector-trading-exec"]);
    for (const marker of ["pwned1", "pwned2", "pwned3", "pwned4"]) expect(existsSync(join(tmp, marker)), marker).toBe(false);
  });
});

// ---------------------------------------------------------------------- the page

describe("the Plugins page", () => {
  it("sends only plugins list, on load and on Refresh, and never polls", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "setTimeout"] });
    const seen = fake(() => listed(LIST));
    page();
    await act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); });
    expect(screen.getByRole("region", { name: "vector-trading-connectors" })).toBeInTheDocument();
    expect(seen.runs).toEqual([["plugins", "list"]]);
    act(() => { vi.advanceTimersByTime(60 * 60 * 1000); });
    expect(seen.runs).toEqual([["plugins", "list"]]);

    fireEvent.click(screen.getByRole("button", { name: /^Refresh$/ }));
    await act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); });
    act(() => { vi.advanceTimersByTime(60 * 60 * 1000); });
    // typing and copying send nothing either
    fireEvent.change(card("vector-trading-exec").getByLabelText("URL"), { target: { value: "https://h.example/o/r" } });
    fireEvent.click(card("vector-trading-exec").getByRole("button", { name: /Copy the Install command/ }));
    fireEvent.click(card("vector-trading-connectors").getByRole("button", { name: /Copy the Remove command/ }));
    await act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); });
    expect(seen.runs).toEqual([["plugins", "list"], ["plugins", "list"]]);
    expect(seen.streams).toEqual([]);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("renders ok, broken and not_installed", async () => {
    fake(() => listed({
      ...LIST,
      items: [
        LIST.items[0]!,
        item({
          name: "vector-trading-exec",
          kind: "execution",
          installed: true,
          version: "0.2.0",
          source: { kind: "folder", path: "/home/u/src/exec", editable: false },
          status: "broken",
          error: "ModuleNotFoundError: No module named 'vector_trading_exec.algos'",
        }),
        item({ name: "vector-trading-other" }),
      ],
    }));
    page();
    const ok = await screen.findByRole("region", { name: "vector-trading-connectors" });
    expect(within(ok).getByText("Loads")).toBeInTheDocument();
    expect(within(ok).getByText("0.3.1")).toBeInTheDocument();
    expect(within(ok).getByText(`git https://git.example.com/acme/vector-trading-connectors at ${SHA.slice(0, 12)}`)).toBeInTheDocument();
    expect(within(ok).getByText("binance:LIVE, okx:LIVE")).toBeInTheDocument();
    const broken = card("vector-trading-exec");
    expect(broken.getByText("Broken")).toBeInTheDocument();
    expect(broken.getByText("folder /home/u/src/exec")).toBeInTheDocument();
    expect(broken.getByText("ModuleNotFoundError: No module named 'vector_trading_exec.algos'")).toBeInTheDocument();
    expect(broken.getByTestId("command-update-vector-trading-exec")).toHaveTextContent(`'${CLI}' plugins update 'vector-trading-exec'`);
    expect(card("vector-trading-other").getByText("Not installed")).toBeInTheDocument();
  });

  it("builds the install command from what is typed, refuses a bad value, and copies exactly what it shows", async () => {
    fake(() => listed(LIST));
    page();
    const exec = within(await screen.findByRole("region", { name: "vector-trading-exec" }));
    expect(exec.getByText("Type a URL or a folder to build the command.")).toBeInTheDocument();
    expect(exec.queryByTestId("command-install-vector-trading-exec")).toBeNull();

    fireEvent.change(exec.getByLabelText("URL"), { target: { value: "http://git.example.com/acme/exec" } });
    expect(exec.getByRole("alert")).toHaveTextContent(/This URL is refused/);
    expect(exec.queryByTestId("command-install-vector-trading-exec")).toBeNull();

    fireEvent.change(exec.getByLabelText("URL"), { target: { value: "https://git.example.com/acme/exec" } });
    expect(exec.getByText(/Without a commit, vth takes the default branch head/)).toBeInTheDocument();
    fireEvent.change(exec.getByLabelText("Commit (optional)"), { target: { value: SHA.slice(0, 7) } });
    expect(exec.getByRole("alert")).toHaveTextContent(/This commit is refused/);
    expect(exec.queryByTestId("command-install-vector-trading-exec")).toBeNull();

    fireEvent.change(exec.getByLabelText("Commit (optional)"), { target: { value: SHA } });
    const shown = exec.getByTestId("command-install-vector-trading-exec").textContent;
    expect(shown).toBe(`'${CLI}' plugins install 'vector-trading-exec' --url 'https://git.example.com/acme/exec' --commit '${SHA}'`);
    fireEvent.click(exec.getByRole("button", { name: "Copy the Install command for vector-trading-exec" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(shown));
    expect(await exec.findByText("Copied")).toBeInTheDocument();

    fireEvent.click(exec.getByRole("button", { name: "Local folder" }));
    fireEvent.change(exec.getByLabelText("Folder"), { target: { value: "/home/u/src/exec\u202e" } });
    expect(exec.getByRole("alert")).toHaveTextContent(/This folder is refused/);
    expect(exec.queryByTestId("command-install-vector-trading-exec")).toBeNull();
    fireEvent.change(exec.getByLabelText("Folder"), { target: { value: "/home/u/src/exec" } });
    expect(exec.getByTestId("command-install-vector-trading-exec")).toHaveTextContent(`'${CLI}' plugins install 'vector-trading-exec' --path '/home/u/src/exec'`);
  });

  it("offers update with a commit for a git source, and remove", async () => {
    fake(() => listed(LIST));
    page();
    const connectors = within(await screen.findByRole("region", { name: "vector-trading-connectors" }));
    const update = () => connectors.getByTestId("command-update-vector-trading-connectors").textContent;
    expect(update()).toBe(`'${CLI}' plugins update 'vector-trading-connectors'`);
    fireEvent.change(connectors.getByLabelText(/^Commit/), { target: { value: SHA2 } });
    expect(update()).toBe(`'${CLI}' plugins update 'vector-trading-connectors' --commit '${SHA2}'`);
    expect(connectors.getByTestId("command-remove-vector-trading-connectors")).toHaveTextContent(`'${CLI}' plugins remove 'vector-trading-connectors'`);
    expect(connectors.queryByLabelText("URL")).toBeNull();
  });

  it("offers no update for an editable folder, an index install or another record", async () => {
    const installed = (source: PluginItem["source"], name: string) => item({ name, installed: true, version: "1.0", source, status: "ok" });
    fake(() => listed({
      ...LIST,
      items: [
        installed({ kind: "folder", path: "/src/c", editable: true }, "vector-trading-connectors"),
        installed(null, "vector-trading-exec"),
        installed({ kind: "other", url: "file:///tmp/x.whl" }, "vector-trading-other"),
      ],
    }));
    page();
    await screen.findByRole("region", { name: "vector-trading-connectors" });
    for (const name of ["vector-trading-connectors", "vector-trading-exec", "vector-trading-other"]) {
      expect(card(name).getByText(/Update works only for a git source/)).toBeInTheDocument();
      expect(card(name).queryByTestId(`command-update-${name}`)).toBeNull();
      expect(card(name).getByTestId(`command-remove-${name}`)).toBeInTheDocument();
    }
    expect(card("vector-trading-connectors").getByText("folder /src/c (editable)")).toBeInTheDocument();
    expect(card("vector-trading-exec").getByText(/no record/)).toBeInTheDocument();
  });

  it("shows text from plugins list as text only, with no link built from it", async () => {
    fake(() => listed({
      ...LIST,
      items: [
        item({
          installed: true,
          version: "<b>1</b>",
          source: { kind: "other", url: "javascript:alert(1)" },
          status: "broken",
          error: "<img src=x onerror=alert(1)> `rm -rf` [x](https://evil.example)",
          provides: ["<script>alert(1)</script>:LIVE"],
        }),
      ],
    }));
    const { container } = page();
    const region = within(await screen.findByRole("region", { name: "vector-trading-connectors" }));
    expect(region.getByText("<img src=x onerror=alert(1)> `rm -rf` [x](https://evil.example)")).toBeInTheDocument();
    expect(region.getByText("other javascript:alert(1)")).toBeInTheDocument();
    expect(region.getByText("<b>1</b>")).toBeInTheDocument();
    expect(region.getByText("<script>alert(1)</script>:LIVE")).toBeInTheDocument();
    expect(container.querySelector("a, img, script, b, iframe")).toBeNull();
  });

  it("shows no command in the frozen build", async () => {
    fake(() => listed({ ...LIST, install_mode: "frozen_sidecar", changes: "none", cli: "/Applications/vth.app/vth", items: LIST.items.map((i) => ({ ...i, installed: false, status: "not_installed", source: null, version: null })) }));
    const { container } = page();
    expect(await screen.findByText("This desktop build cannot load plugin packages. Install vth with Python to use them.")).toBeInTheDocument();
    expect(container.querySelector("input, pre[data-testid]")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Copy/ })).toBeNull();
    expect(screen.queryByText(en["plugins.restart"])).toBeNull();
  });

  it("shows no command on Windows and points to the docs", async () => {
    fake(() => listed({ ...LIST, changes: "by_hand", cli: "C:\\vth\\Scripts\\vth.exe" }));
    const { container } = page();
    expect(await screen.findByText("docs/cli/14_plugins.md")).toBeInTheDocument();
    expect(container.querySelector("input, pre[data-testid]")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Copy/ })).toBeNull();
    expect(container.textContent).not.toContain("pip install");
  });

  it("warns when cli is vth from PATH, and builds nothing from a cli it refuses", async () => {
    let cli = "vth";
    fake(() => listed({ ...LIST, cli }));
    page();
    expect(await screen.findByText(/No vth was found next to the Python of this vth/)).toBeInTheDocument();
    expect(card("vector-trading-connectors").getByTestId("command-remove-vector-trading-connectors")).toHaveTextContent("'vth' plugins remove 'vector-trading-connectors'");

    cli = "/opt/it's\u202e/vth";
    fireEvent.click(screen.getByRole("button", { name: /^Refresh$/ }));
    expect(await screen.findByText(/cannot go into a command safely/)).toBeInTheDocument();
    expect(screen.getByText(cli)).toBeInTheDocument();
    expect(document.querySelector("pre[data-testid], input")).toBeNull();
  });

  it("says to restart with the CLI's own text", () => {
    const manager = readFileSync(join(ROOT, "vector_trading/services/plugin_manager.py"), "utf8");
    expect(manager).toContain(`RESTART = "${en["plugins.restart"]}"`);
  });

  it("never claims that a typed commit belongs to the repository", () => {
    expect(en["plugins.trust"]).toContain("the URL does not prove that a typed commit belongs to it");
    for (const text of [...Object.values(en), ...Object.values(viMessages)]) {
      expect(text).not.toMatch(/commit (is|was) (verified|checked) (against|in) the repository/i);
    }
  });

  it("shows an error from plugins list and recovers on Refresh", async () => {
    let fail = true;
    const seen = fake(() => (fail ? { ok: false, schema: "vt.error.v1", error: { code: "DATA_ERROR", message: "the check took longer than 60 s" } } : listed(LIST)));
    page();
    expect(await screen.findByRole("alert")).toHaveTextContent("vth plugins list failed: the check took longer than 60 s");
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: /^Refresh$/ }));
    expect(await screen.findByRole("region", { name: "vector-trading-exec" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(seen.runs).toEqual([["plugins", "list"], ["plugins", "list"]]);
  });

  it("reads in Vietnamese", async () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    fake(() => listed(LIST));
    page();
    expect(await screen.findByRole("heading", { level: 1, name: "Plugins" })).toBeInTheDocument();
    expect(screen.getByText(viMessages["plugins.howTo"])).toBeInTheDocument();
    expect(screen.getByText(viMessages["plugins.restart"])).toBeInTheDocument();
    expect(card("vector-trading-connectors").getByText("Nạp được")).toBeInTheDocument();
    expect(card("vector-trading-exec").getByText("Chưa cài")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Làm mới$/ })).toBeInTheDocument();
  });
});

describe("the nav item", () => {
  it("sits after Connections in the System menu and opens /plugins", async () => {
    fake(() => listed(LIST));
    const router = createMemoryRouter(
      [{ element: <Layout />, children: [{ path: "/", element: <p>home</p> }, { path: "/connections", element: <p>connections</p> }, { path: "/plugins", element: <Plugins /> }] }],
      { initialEntries: ["/"] },
    );
    render(
      <I18nProvider>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /^System/ }));
    const items = screen.getAllByRole("menuitem").map((item) => item.textContent);
    expect(items.findIndex((text) => text?.startsWith("Plugins"))).toBe(items.findIndex((text) => text?.startsWith("Connections")) + 1);
    fireEvent.click(screen.getByRole("menuitem", { name: "Plugins" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Plugins" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/plugins");
    expect(await screen.findByRole("region", { name: "vector-trading-exec" })).toBeInTheDocument();
  });
});

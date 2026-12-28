import { describe, expect, it } from "vitest";
import {
  ATTACH_FILES,
  NOT_SUPPORTED,
  TOO_LARGE,
  TOO_MANY,
  addFiles,
  afterTurn,
  bytesText,
  canSend,
  chipsOf,
  editQueued,
  fixOf,
  insertMention,
  kindOfFile,
  mentionOptions,
  mentionQuery,
  nextName,
  patchFile,
  refusalOf,
  removeFile,
  retryFile,
  sentFiles,
  storedName,
  stripMention,
  tokensShort,
  usageOf,
  type ComposerFile,
  type QueuedMessage,
} from "../src/screens/chat/composerModel";

// The pure part of the composer of Chat (UX11-39): files within the PC's caps, the words that point at them, the
// follow-ups that wait, the `@` menu and the usage ring.

const MIB = 1_048_576;

function ids() {
  let next = 0;
  return () => {
    next += 1;
    return `a${next}`;
  };
}

const facts = (name: string, size = 1_000, type = "") => ({ name, size, type });

describe("the kind of a file", () => {
  it("takes the types the PC proves by their bytes, by the extension", () => {
    expect(["a.png", "b.JPG", "c.jpeg", "d.gif", "e.webp"].map(kindOfFile)).toEqual(["image", "image", "image", "image", "image"]);
    expect(kindOfFile("report.pdf")).toBe("pdf");
    expect([kindOfFile("bars.csv"), kindOfFile("bars.tsv")]).toEqual(["data", "data"]);
    expect(["a.txt", "b.md", "c.py", "d.yaml", "e.yml", "f.toml", "g.json", "h.sql", "i.ts", "j.tsx", "k.js", "l.log"].every((name) => kindOfFile(name) === "text")).toBe(true);
  });

  it("refuses what the PC refuses: svg, bmp, xlsx, parquet and no extension", () => {
    expect(["logo.svg", "scan.bmp", "book.xlsx", "bars.parquet", "Makefile"].map(kindOfFile)).toEqual([null, null, null, null, null]);
  });
});

describe("attaching files", () => {
  it("adds a tile that uploads and the words that point at it", () => {
    const result = addFiles([], "Look at", [facts("chart.png"), facts("notes.md")], ids());
    expect(result.files.map((file) => [file.name, file.kind, file.state])).toEqual([
      ["chart.png", "image", "uploading"],
      ["notes.md", "text", "uploading"],
    ]);
    expect(result.draft).toBe("Look at Image #1 File #2 ");
    expect(result.started).toEqual(["a1", "a2"]);
  });

  it("refuses a file of another type, one over 10 MiB, and the eleventh, each with its words", () => {
    const ten = addFiles([], "", Array.from({ length: ATTACH_FILES }, (_, at) => facts(`f${at}.txt`)), ids());
    const more = addFiles(ten.files, ten.draft, [facts("logo.svg"), facts("big.csv", 10 * MIB + 1), facts("eleven.txt")], () => "x");
    expect(more.files.slice(ATTACH_FILES).map((file) => [file.state, file.error])).toEqual([
      ["error", NOT_SUPPORTED],
      ["error", TOO_LARGE],
      ["error", TOO_MANY],
    ]);
    expect(more.started).toEqual([null, null, null]);
    expect(more.draft).toBe(ten.draft);
    expect(fixOf(TOO_LARGE)).toBe("Choose a file under 10 MB");
    expect(fixOf(NOT_SUPPORTED)).toBe("Use an image, PDF, CSV or text file");
    expect(fixOf(TOO_MANY)).toBeNull();
  });

  it("takes exactly 10 MiB", () => {
    expect(addFiles([], "", [facts("edge.csv", 10 * MIB)], ids()).files[0]?.state).toBe("uploading");
  });

  it("takes a file away with its words, and the files after it count one less", () => {
    const added = addFiles([], "", [facts("a.png"), facts("b.png"), facts("c.pdf")], ids());
    const draft = `${added.draft}compare Image #2 with File #3`;
    const gone = removeFile(added.files, draft, "a1");
    expect(gone.files.map((file) => file.name)).toEqual(["b.png", "c.pdf"]);
    expect(gone.draft).toBe("Image #1 File #2 compare Image #1 with File #2");
  });

  it("retries only an upload that failed, and puts its words back", () => {
    const added = addFiles([], "", [facts("a.png")], ids());
    const failed = patchFile(added.files, "a1", { state: "error", error: "Upload failed", retryable: true });
    const again = retryFile(failed, "", "a1");
    expect(again.started).toBe(true);
    expect(again.files[0]?.state).toBe("uploading");
    expect(again.draft).toBe("Image #1 ");
    const refused = patchFile(added.files, "a1", { state: "error", error: TOO_LARGE, retryable: false });
    expect(retryFile(refused, "", "a1").started).toBe(false);
  });

  it("sends the names the PC stored, and waits while a file uploads", () => {
    const added = addFiles([], "", [facts("a.png"), facts("b.md")], ids());
    expect(canSend(added.draft, added.files)).toBe(false);
    const ready: ComposerFile[] = added.files.map((file) => ({ ...file, state: "ready", stored: `s-${file.name}` }));
    expect(canSend(added.draft, ready)).toBe(true);
    expect(canSend("   ", ready)).toBe(false);
    expect(sentFiles([...ready, { ...ready[0]!, id: "x", state: "error", stored: null }]).map((file) => file.id)).toEqual(["s-a.png", "s-b.md"]);
    expect(chipsOf(ready, ["analyst"])).toEqual(["Image #1", "File #2", "@analyst"]);
  });
});

describe("the name the PC stores", () => {
  it("keeps a name the PC takes and makes any other one take", () => {
    expect(storedName("chart.png")).toBe("chart.png");
    expect(storedName("report (1).PDF")).toBe("report _1.pdf");
    expect(storedName("../../etc/passwd.txt")).toBe("etc_passwd.txt");
    expect(storedName(".hidden.md")).toBe("hidden.md");
    expect(storedName("a..b.csv")).toBe("a.b.csv");
    expect(storedName("✓.png")).toBe("file.png");
    expect(storedName(`${"x".repeat(200)}.json`)).toHaveLength(128);
  });

  it("tries another name when the PC has the name with other bytes", () => {
    expect(nextName("image.png", 2)).toBe("image-2.png");
    expect(nextName("notes", 3)).toBe("notes-3");
  });

  it("says why the PC refused a file, and whether trying again helps", () => {
    expect(refusalOf("CHAT_FILE_TOO_LARGE", "x")).toEqual({ error: TOO_LARGE, retryable: false });
    expect(refusalOf("CHAT_FILE_TYPE", "x")).toEqual({ error: NOT_SUPPORTED, retryable: false });
    expect(refusalOf("CHAT_FILE_LIMIT", "x")).toEqual({ error: "This chat has 10 files already", retryable: false });
    expect(refusalOf("NETWORK", "Cannot reach the PC.")).toEqual({ error: "Cannot reach the PC.", retryable: true });
  });

  it("writes sizes short", () => {
    expect([bytesText(12), bytesText(340 * 1_024), bytesText(2.4 * MIB)]).toEqual(["12 B", "340 KB", "2.4 MB"]);
  });
});

describe("the follow-ups that wait", () => {
  const queue: QueuedMessage[] = [
    { id: "q1", text: "first", files: [], ref: null },
    { id: "q2", text: "second", files: [{ id: "a.png", name: "a.png", kind: "image", size: "12 B" }], ref: null },
  ];

  it("sends the first when the turn ends well", () => {
    expect(afterTurn(queue, "done", null, null)).toEqual({ send: queue[0], queue: [queue[1]], hold: null });
  });

  it("holds them when the turn was stopped or failed", () => {
    expect(afterTurn(queue, "cancelled", null, null)).toEqual({ send: null, queue, hold: "stopped" });
    expect(afterTurn(queue, "failed", null, null)).toEqual({ send: null, queue, hold: "failed" });
    expect(afterTurn(queue, "done", "stopped", null).send).toBeNull();
  });

  it("sends the one picked with Send now, whatever stopped the turn", () => {
    expect(afterTurn(queue, "cancelled", "stopped", "q2")).toEqual({ send: queue[1], queue: [queue[0]], hold: null });
  });

  it("has nothing to do with no queue", () => {
    expect(afterTurn([], "cancelled", null, null)).toEqual({ send: null, queue: [], hold: null });
  });

  it("edits a follow-up, and keeps it when the edit is empty", () => {
    expect(editQueued(queue, "q1", "  better  ")[0]?.text).toBe("better");
    expect(editQueued(queue, "q1", "   ")[0]?.text).toBe("first");
  });
});

describe("the @ menu", () => {
  const bots = [
    { id: "analyst", name: "Analyst", enabled: true },
    { id: "researcher", name: "Researcher", enabled: true },
    { id: "sleeper", name: "Sleeper", enabled: false },
  ];
  const refs = [
    { kind: "run" as const, url: "/research/runs/r_1", label: "r_1", detail: "mom on panel" },
    { kind: "dataset" as const, url: "/research/datasets/panel", label: "panel", detail: "1m" },
  ];

  it("opens on an @ typed at the end, not inside a word", () => {
    expect(mentionQuery("Please ask @re")).toBe("re");
    expect(mentionQuery("@")).toBe("");
    expect(mentionQuery("mail me@home")).toBeNull();
    expect(mentionQuery("@re and more")).toBeNull();
  });

  it("lists the agents that are on, then the runs and datasets", () => {
    expect(mentionOptions("", bots, refs).agents.map((agent) => agent.id)).toEqual(["analyst", "researcher"]);
    expect(mentionOptions("re", bots, refs).agents.map((agent) => agent.id)).toEqual(["researcher"]);
    expect(mentionOptions("panel", bots, refs).refs.map((ref) => ref.label)).toEqual(["r_1", "panel"]);
    expect(mentionOptions("zebra", bots, refs)).toEqual({ agents: [], refs: [] });
  });

  it("writes the handle in place of the words typed, or takes them away", () => {
    expect(insertMention("Please ask @re", "researcher")).toBe("Please ask @researcher ");
    expect(stripMention("Look at @pan")).toBe("Look at ");
  });
});

describe("the usage ring", () => {
  it("says how much of the window the last turn used", () => {
    expect(usageOf(54_500, 400_000)).toEqual({ value: 54_500 / 400_000, text: "54.5k of 400k tokens used" });
    expect(usageOf(2_000_000, 1_200_000)).toEqual({ value: 1, text: "2M of 1.2M tokens used" });
    expect(tokensShort(999)).toBe("999");
  });

  it("is not drawn when the harness does not tell", () => {
    expect(usageOf(null, 200_000)).toBeNull();
    expect(usageOf(10, null)).toBeNull();
    expect(usageOf(10, 0)).toBeNull();
  });
});

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ALERT_KINDS } from "../../../design/contract/alerts";
import { isPlainLine } from "../../../design/contract/chatList";
import { translate, unmarked } from "../../../design/i18n";
import { ALERTS } from "../../../screens/activity/__tests__/pictures";
import { alertLine, alertText } from "../words";

const SCHEMA = join(__dirname, "../../../../../../vector_trading/cli/schemas/vt.alerts.list.v1.json");
const ERRORS = join(__dirname, "../../../../../../vector_trading/services/live_session_base.py");

const ended = (code: string, said = "it ended.") =>
  ({ kind: "live_session_stopped", title: "a:main stopped", message: `${said} Code ${code}. Start it again with vth live start a:main`, details: { account: "a:main", session: "l_1", code, bar: null } }) as const;
const stopped = (...of: Parameters<typeof ended>) => alertText(ended(...of))!;
/** Two lines of a row on the smallest phone at the largest size of the app hold this many letters. */
const ROW = 46;
const waiting = (message: string) => alertText({ kind: "live_session_waiting", title: "a:main waits", message, details: { reason: "FEED" } })!;

describe("the kinds of alerts", () => {
  it("are those of the schema: a new one there has to get its words here", () => {
    const schema = JSON.parse(readFileSync(SCHEMA, "utf8")) as { $defs: { alert: { properties: { kind: { enum: string[] } } } } };
    expect([...ALERT_KINDS].sort()).toEqual([...schema.$defs.alert.properties.kind.enum].sort());
    expect([...new Set(Object.values(ALERTS).map((alert) => alert.kind))].sort()).toEqual([...ALERT_KINDS].sort());
  });

  it.each(Object.entries(ALERTS))("%s says its title and its line in both languages, without a command or an error's code", (_name, alert) => {
    const text = alertText(alert)!;
    expect(isPlainLine(text)).toBe(true);
    expect(text).not.toMatch(/[A-Z]{3,}_[A-Z]|\bvth [a-z]+ [a-z]/);
    for (const line of [alert.title, text]) {
      expect(translate(line, "vi")).not.toBe(line);
    }
  });
});

describe("why a live session ended", () => {
  const codes = [...readFileSync(ERRORS, "utf8").matchAll(/"(LIVE_SESSION_\w+)"/g)].map((found) => found[1]!);

  it.each([...codes, "SOMETHING_NEW"])("%s is said without its code, with what to do, in both languages", (code) => {
    const text = stopped(code);
    expect(text).not.toContain(code);
    expect(text).toMatch(/PC|demo/);
    expect(translate(text, "vi")).not.toBe(text);
  });

  it.each([...codes, "SOMETHING_NEW"])("%s has a line of a list that no phone cuts, and the opened alert says more", (code) => {
    for (const said of ["it ended.", "the venue gave no good answer for 24 hours."]) {
      const line = alertLine(ended(code, said))!;
      expect(translate(line, "vi")).not.toBe(line);
      expect(translate(line, "vi").length).toBeLessThanOrEqual(ROW);
      expect(stopped(code, said).length).toBeGreaterThan(line.length);
    }
  });

  it("tells three failed bars from a venue that gave no answer for a day", () => {
    expect(stopped("LIVE_SESSION_FAILING", "3 bars in a row failed with ORDER_REJECTED.")).toContain("Three bars in a row failed");
    expect(stopped("LIVE_SESSION_FAILING", "the venue gave no good answer for 24 hours. Nothing is sent.")).toContain("no good answer for 24 hours");
  });
});

describe("a session that waits for a bar", () => {
  it("names the dataset as it is, and no command", () => {
    const text = waiting("No new bar of btc-1h since 10:00 UTC. Check: vth data follow --list");
    expect(unmarked(text)).toBe("No new bar of btc-1h since 10:00 UTC. Check the data feed on the PC.");
    expect(unmarked(translate(text, "vi"))).toBe("Không có bar mới của btc-1h từ 10:00 UTC. Kiểm tra nguồn dữ liệu trên PC.");
  });

  it.each(["No new bar since 10:00 UTC. Check: vth data follow --list", "Something else."])("has words without a dataset: %s", (message) => {
    const text = waiting(message);
    expect(text).toMatch(/^No new bar.*Check the data feed on the PC\.$/);
    expect(translate(text, "vi")).toMatch(/^Không có bar mới/);
  });
});

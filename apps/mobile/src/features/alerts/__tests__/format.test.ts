import { en, vi } from "../../../i18n";
import { alert } from "./fixtures";
import { countMark, detailLines, formatDuration, severityWord } from "../format";

describe("alert words and formats (Spec 30 sections 6.9 and 14.9)", () => {
  it("writes a duration in words", () => {
    expect(formatDuration(800)).toBe("800 ms");
    expect(formatDuration(1200)).toBe("1.2 s");
    expect(formatDuration(12_400)).toBe("12 s");
    expect(formatDuration(72_000)).toBe("1m 12s");
    expect(formatDuration(161_000)).toBe("2m 41s");
    expect(formatDuration(120_000)).toBe("2m 00s");
    expect(formatDuration(7_500_000)).toBe("2h 05m");
    expect(formatDuration(-1)).toBe("-");
    expect(formatDuration(Number.NaN)).toBe("-");
  });

  it("marks x2 above one event and nothing for one", () => {
    expect(countMark(alert(1, { count: 1 }))).toBeNull();
    expect(countMark(alert(1, { count: 2 }))).toBe("x2");
  });

  it("names the severity in each language", () => {
    expect(severityWord(en, "critical")).toBe("Critical");
    expect(severityWord(vi, "critical")).toBe("Nghiêm trọng");
    expect(severityWord(en, "warning")).toBe("Warning");
    expect(severityWord(en, "info")).toBe("Info");
  });

  it("turns the details into label and value lines in the PC's order", () => {
    const lines = detailLines(
      en,
      alert(2, { kind: "paper_stopped", details: { session: "p_1", reason: "data_end", by: null, equity: 8578.57, bars: 1204, extra_field: "x" } })
    );
    expect(lines.map((line) => [line.label, line.value])).toEqual([
      ["Session", "p_1"],
      ["Reason", "The feed ran out of bars"],
      ["Stopped by", "-"],
      ["Equity", "8,578.57"],
      ["Bars", "1,204"],
      ["Extra field", "x"],
    ]);
  });

  it("keeps a halt's reason as the PC wrote it, and words the sign-in cause", () => {
    expect(detailLines(en, alert(3, { kind: "live_halted", details: { reason: "halted from work phone" } }))[0].value).toBe("halted from work phone");
    expect(detailLines(vi, alert(4, { kind: "needs_sign_in", details: { cause: "failed" } }))[0].value).toBe("Thông tin đăng nhập đã lưu bị từ chối");
  });
});

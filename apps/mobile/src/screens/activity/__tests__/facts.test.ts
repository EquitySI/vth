import { localTime } from "../facts";

describe("the time of something that happened", () => {
  it.each([
    ["UTC", "2026-12-27T04:06:59Z", "2026-12-27 04:06 UTC"],
    ["Asia/Ho_Chi_Minh", "2026-12-27T04:06:59.381886+00:00", "2026-12-27 11:06 UTC+7"],
    ["Asia/Ho_Chi_Minh", "2026-12-31T20:00:00Z", "2027-01-01 03:00 UTC+7"],
    ["America/New_York", "2026-07-01T02:30:00Z", "2026-06-30 22:30 UTC-4"],
    ["America/St_Johns", "2026-12-27T04:06:00Z", "2026-12-27 00:36 UTC-3:30"],
    ["Asia/Kathmandu", "2026-12-27T20:00:00Z", "2026-12-28 01:45 UTC+5:45"],
  ])("in %s names the zone it is in", (zone, iso, words) => {
    expect(localTime(iso, zone)).toBe(words);
  });

  it("that no one can read is a dash", () => {
    expect(localTime("soon")).toBe("-");
  });
});

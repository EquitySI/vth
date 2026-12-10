import { equityLabel, pointsFor } from "../format";

const lastBar = "2024-01-02T00:00:00Z";
const thinned = [
  { t: "2024-01-01T01:00:00Z", v: 10_000, t_last: "2024-01-01T03:00:00Z", bars: 3 },
  { t: "2024-01-01T04:00:00Z", v: 10_100, t_last: lastBar, bars: 21 },
];

describe("pointsFor", () => {
  it("keeps what a thinned point stands for", () => {
    expect(pointsFor(thinned)[1]).toEqual({ t: Date.parse("2024-01-01T04:00:00Z"), v: 10_100, bars: 21, last: Date.parse(lastBar) });
    expect(pointsFor([{ t: "2024-01-01T00:00:00Z", v: 1 }])[0]).toEqual({ t: Date.parse("2024-01-01T00:00:00Z"), v: 1 });
  });

  it("names the last day of the last bucket", () => {
    expect(equityLabel("Equity", thinned, null, String)).toContain("from 2024-01-01 to 2024-01-02");
  });
});

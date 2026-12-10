import { translate } from "../translate";
import { areas } from "../vi";

describe("translate", () => {
  it("keeps English as it is and anything the catalog does not have", () => {
    expect(translate("Cancel", "en")).toBe("Cancel");
    expect(translate("mom_20 is a name", "vi")).toBe("mom_20 is a name");
  });

  it("takes an exact entry and keeps the space around it", () => {
    expect(translate(" Cancel ", "vi")).toBe(" Hủy ");
  });

  it("fills a pattern's holes, translating the ones the catalog has", () => {
    expect(translate("Remove Settings", "vi")).toBe("Gỡ Cài đặt");
    expect(translate("Remove mom_20", "vi")).toBe("Gỡ mom_20");
    expect(translate("3 of 7", "vi")).toBe("3/7");
  });

  it("lets {n} take only numbers and a hole never take prose", () => {
    expect(translate("Chief of staff", "vi")).toBe("Chief of staff");
    expect(translate("Remove the thing nobody listed", "vi")).toBe("Remove the thing nobody listed");
  });

  it("has one translation for a text, whichever files hold it", () => {
    const seen = new Map<string, string>();
    const clashes: string[] = [];
    for (const [area, entries] of Object.entries(areas)) {
      for (const [key, value] of Object.entries(entries)) {
        if (seen.has(key) && seen.get(key) !== value) {
          clashes.push(`${area}: ${key}`);
        }
        seen.set(key, value);
      }
    }
    expect(clashes).toEqual([]);
  });
});

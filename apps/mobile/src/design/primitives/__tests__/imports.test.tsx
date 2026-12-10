import * as kit from "..";
import * as testing from "../testing";
import { VALUES } from "./screenImports";

describe("what the screens import", () => {
  it("is exported by the index, every name of it", () => {
    const missing = VALUES.filter((name) => !(name in kit));
    expect(missing).toEqual([]);
  });

  it("has the screens' test helpers, which the screens' tests import from the kit's own testing module", () => {
    expect(Object.keys(testing).sort()).toEqual(["openOptions", "pickValue", "selectControl"]);
  });
});

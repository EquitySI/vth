import { readFileSync } from "fs";
import { join } from "path";
import { themes } from "../../../design/tokens/tokens";

// The launch screen is the colour of the app's page, in the light theme and in the dark one (D-135), so the app opens
// onto the shape of the shell and not onto a white flash.

const config = JSON.parse(readFileSync(join(__dirname, "..", "..", "..", "..", "app.json"), "utf8")).expo;

describe("the launch screen", () => {
  it("is the page colour of the light theme, and of the dark theme for a phone set to dark", () => {
    expect(config.splash.backgroundColor).toBe(themes.light.app.page);
    expect(config.splash.dark.backgroundColor).toBe(themes.dark.app.page);
  });

  it("gives the window behind the app the same light colour", () => {
    expect(config.backgroundColor).toBe(themes.light.app.page);
    expect(config.ios.backgroundColor).toBe(themes.light.app.page);
    expect(config.android.backgroundColor).toBe(themes.light.app.page);
  });
});

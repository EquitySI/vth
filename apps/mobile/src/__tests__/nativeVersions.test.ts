import listed from "expo/bundledNativeModules.json";
import manifest from "../../package.json";

// The native packages match the versions the installed Expo SDK was built with (FINAL-36). No other check of the
// repository compiles native code, so a package behind that list is first seen when a phone build fails.

/** Packages that stay behind the list, each with its version, the listed one and the reason. Remove a line when it moves. */
const EXCEPTIONS: Record<string, { version: string; listed: string; reason: string }> = {
  "@react-native-community/netinfo": {
    version: "11.4.1",
    listed: "12.0.1",
    reason: "a new major version of the module that tells the app it is offline: it needs its own change and test",
  },
  "expo-application": {
    version: "58.0.3",
    listed: "~58.1.2",
    reason: "the new minor version adds the App Store environment, which the app does not read; it reads the version only",
  },
  "expo-build-properties": {
    version: "58.0.3",
    listed: "~58.0.12",
    reason: "runs at prebuild only, and the new option (build expo-modules-core from source) is not used",
  },
  "expo-clipboard": {
    version: "58.0.3",
    listed: "~58.0.4",
    reason: "the newer patch adds two iOS options of setStringAsync that the app does not pass",
  },
  "expo-device": {
    version: "58.0.3",
    listed: "~58.0.5",
    reason: "the app reads the device's name and model only, which the newer patches do not change",
  },
};

/** The list holds exact versions and `~a.b.c` ranges: the same a.b and at least c. Anything else is an error, never a pass. */
function matches(version: string, wanted: string): boolean {
  const parts = (text: string) => {
    const found = /^(\d+)\.(\d+)\.(\d+)$/.exec(text);
    if (!found) throw new Error(`not an exact version: ${text}`);
    return found.slice(1).map(Number);
  };
  const [major, minor, patch] = parts(version);
  const [wantedMajor, wantedMinor, wantedPatch] = parts(wanted.replace(/^~/, ""));
  if (major !== wantedMajor || minor !== wantedMinor) return false;
  return wanted.startsWith("~") ? patch >= wantedPatch : patch === wantedPatch;
}

const pinned: Record<string, string> = { ...manifest.dependencies, ...manifest.devDependencies };
const sdk: Record<string, string> = listed;

describe("the native packages and the installed Expo SDK", () => {
  it("compares exact versions and ~ ranges", () => {
    expect(matches("15.16.0", "15.16.0")).toBe(true);
    expect(matches("15.15.1", "15.16.0")).toBe(false);
    expect(matches("58.0.22", "~58.0.18")).toBe(true);
    expect(matches("58.0.3", "~58.0.12")).toBe(false);
    expect(matches("58.1.0", "~58.0.12")).toBe(false);
    expect(() => matches("^15.16.0", "15.16.0")).toThrow("not an exact version");
    expect(() => matches("15.16.0", ">=15.16.0")).toThrow("not an exact version");
  });

  it("has every package at the listed version, except the exceptions as they are written above", () => {
    const behind = Object.keys(pinned)
      .filter((name) => name in sdk && !matches(pinned[name], sdk[name]))
      .map((name) => `${name} ${pinned[name]}, the SDK lists ${sdk[name]}`);
    const excepted = Object.entries(EXCEPTIONS).map(([name, e]) => `${name} ${e.version}, the SDK lists ${e.listed}`);
    expect(behind.sort()).toEqual(excepted.sort());
  });
});

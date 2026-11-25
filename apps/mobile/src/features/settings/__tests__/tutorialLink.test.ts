import * as Linking from "expo-linking";
import { buildTutorialUrl, openTutorial } from "../tutorialLink";

jest.mock("expo-linking", () => ({
  openURL: jest.fn(),
}));

describe("buildTutorialUrl", () => {
  it("builds an http URL with the /tutorial suffix", () => {
    expect(buildTutorialUrl({ scheme: "http", host: "192.168.1.50", port: 8765 })).toBe(
      "http://192.168.1.50:8765/tutorial"
    );
  });

  it("builds an https URL with the /tutorial suffix", () => {
    expect(buildTutorialUrl({ scheme: "https", host: "pc.example.net", port: 443 })).toBe(
      "https://pc.example.net:443/tutorial"
    );
  });

  it("brackets IPv6 literals", () => {
    expect(buildTutorialUrl({ scheme: "http", host: "fd7a:115c:a1e0::1", port: 8765 })).toBe(
      "http://[fd7a:115c:a1e0::1]:8765/tutorial"
    );
  });

  it("returns null when not paired", () => {
    expect(buildTutorialUrl(null)).toBeNull();
    expect(buildTutorialUrl(undefined)).toBeNull();
  });
});

describe("openTutorial", () => {
  const pairing = { scheme: "https" as const, host: "pc.example.net", port: 8765 };

  beforeEach(() => {
    jest.clearAllMocks();
    (Linking.openURL as jest.Mock).mockResolvedValue(true);
  });

  it("opens the tutorial URL", async () => {
    await expect(openTutorial(pairing)).resolves.toBe("opened");
    expect(Linking.openURL).toHaveBeenCalledWith("https://pc.example.net:8765/tutorial");
  });

  it("does not call openURL when unpaired", async () => {
    await expect(openTutorial(null)).resolves.toBe("unpaired");
    expect(Linking.openURL).not.toHaveBeenCalled();
  });

  it("reports failure instead of throwing when openURL rejects", async () => {
    (Linking.openURL as jest.Mock).mockRejectedValue(new Error("no browser"));
    await expect(openTutorial(pairing)).resolves.toBe("failed");
  });
});

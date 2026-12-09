import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Profiles } from "../src/pages/Profiles";
import { body, renderIn, useResearchTransport } from "./fixtures/research";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

useResearchTransport();

describe("English stays the default", () => {
  it("Profiles", async () => {
    renderIn("en", <Profiles />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Market profiles");
    expect(await screen.findByText("valid")).toBeTruthy();
    expect(body()).toContain("Validate a profile (YAML)");
  });
});

describe("Vietnamese", () => {
  it("Profiles", async () => {
    renderIn("vi", <Profiles />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Market profiles");
    expect(await screen.findByText("hợp lệ")).toBeTruthy();
    expect(screen.getByText("có sẵn")).toBeTruthy();
    expect(screen.getByText("Trạng thái")).toBeTruthy();
    expect(screen.getByText("Kiểm tra một profile (YAML)")).toBeTruthy();
    expect(screen.getByText("Fees (bps)")).toBeTruthy();
  });
});

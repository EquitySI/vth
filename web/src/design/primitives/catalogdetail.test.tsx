import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ExtLink, InstallMethod, PlainText, ShotViewer, VersionLog, isHttps, isLongText, type ShotItem, type VersionLogSection } from "./index";

const ITEMS: ShotItem[] = ["Cover", "Screenshot 1", "Screenshot 2", "Screenshot 3"].map((name, at) => ({ id: `s${at}`, name, alt: `${name} shows something worth reading, in words` }));

function Strip({ onSelect }: { onSelect?: (index: number) => void }) {
  const [active, setActive] = useState(0);
  return (
    <ShotViewer
      label="Pictures of x/y"
      items={ITEMS}
      active={active}
      onSelect={(index) => {
        setActive(index);
        onSelect?.(index);
      }}
      main={<span>{`main ${active}`}</span>}
      thumb={(item) => <span>{item.name}</span>}
    />
  );
}

describe("the strip of pictures", () => {
  it("names each picture, shows the alt text of the one shown, and has one tab stop", () => {
    render(<Strip />);
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((tab) => tab.getAttribute("aria-label"))).toEqual(ITEMS.map((item) => item.name));
    expect(tabs.map((tab) => tab.tabIndex)).toEqual([0, -1, -1, -1]);
    expect(screen.getByText(ITEMS[0]?.alt ?? "")).toBeInTheDocument();
    expect(screen.getByText("1 / 4")).toBeInTheDocument();
  });

  it("moves with the arrow keys, Home and End, and the focus goes with the picture", () => {
    render(<Strip />);
    const tabs = () => screen.getAllByRole("tab");
    fireEvent.keyDown(tabs()[0] as HTMLElement, { key: "ArrowRight" });
    expect(tabs()[1]).toHaveAttribute("aria-selected", "true");
    expect(tabs()[1]).toHaveFocus();
    fireEvent.keyDown(tabs()[1] as HTMLElement, { key: "End" });
    expect(tabs()[3]).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("4 / 4")).toBeInTheDocument();
    fireEvent.keyDown(tabs()[3] as HTMLElement, { key: "ArrowRight" });
    expect(tabs()[3]).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(tabs()[3] as HTMLElement, { key: "ArrowLeft" });
    expect(tabs()[2]).toHaveFocus();
    fireEvent.keyDown(tabs()[2] as HTMLElement, { key: "Home" });
    expect(tabs()[0]).toHaveFocus();
    fireEvent.keyDown(tabs()[0] as HTMLElement, { key: "ArrowLeft" });
    expect(tabs()[0]).toHaveAttribute("aria-selected", "true");
  });

  it("selects with a press, and shows no strip for one picture", () => {
    const onSelect = vi.fn();
    const first = render(<Strip onSelect={onSelect} />);
    fireEvent.click(screen.getAllByRole("tab")[2] as HTMLElement);
    expect(onSelect).toHaveBeenCalledWith(2);
    first.unmount();
    render(<ShotViewer label="One" items={ITEMS.slice(0, 1)} active={0} onSelect={() => undefined} main={<span>main</span>} thumb={() => <span />} />);
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
  });
});

describe("plain text", () => {
  const noop = () => undefined;

  it("shows markup as the characters it is, never as elements", () => {
    const { container } = render(<PlainText label="Description" text={'Hello <b>bold</b> <script>alert(1)</script> <a href="https://x.y">link</a>\n<img src=x onerror=alert(1)>'} limit={8_000} expanded onToggle={noop} />);
    expect(container.querySelector("script, b, a, img")).toBeNull();
    expect(screen.getByRole("group", { name: "Description" }).textContent).toContain("<script>alert(1)</script>");
  });

  it("is not translated and keeps its line breaks", () => {
    render(<PlainText label="Description" text={"one\ntwo"} limit={100} expanded onToggle={noop} />);
    const block = screen.getByRole("group", { name: "Description" });
    expect(block).toHaveAttribute("translate", "no");
    expect(block.textContent).toBe("one\ntwo");
  });

  it("cuts a text over its limit and says so, with the count", () => {
    render(<PlainText label="Description" text={"a".repeat(120)} limit={100} expanded onToggle={noop} />);
    expect(screen.getByRole("group", { name: "Description" }).textContent).toHaveLength(100);
    expect(screen.getByText("Shown up to 100 characters; the rest is cut.")).toBeInTheDocument();
  });

  it("collapses a long text to a few lines with Show more and Show less", () => {
    const text = Array.from({ length: 20 }, (_, at) => `line ${at}`).join("\n");
    expect(isLongText(text)).toBe(true);
    expect(isLongText("short")).toBe(false);
    const onToggle = vi.fn();
    const closed = render(<PlainText label="Description" text={text} limit={8_000} expanded={false} onToggle={onToggle} />);
    expect(screen.getByRole("group", { name: "Description" })).toHaveAttribute("data-clamped", "true");
    fireEvent.click(screen.getByRole("button", { name: /Show more/ }));
    expect(onToggle).toHaveBeenCalled();
    closed.unmount();
    render(<PlainText label="Description" text={text} limit={8_000} expanded onToggle={onToggle} />);
    expect(screen.getByRole("group", { name: "Description" })).not.toHaveAttribute("data-clamped");
    expect(screen.getByRole("button", { name: /Show less/ })).toBeInTheDocument();
  });

  it("has no Show more for a short text", () => {
    render(<PlainText label="Description" text="short" limit={8_000} expanded={false} onToggle={noop} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("the version log", () => {
  const sections: VersionLogSection[] = Array.from({ length: 8 }, (_, at) => ({ version: `1.${8 - at}.0`, released: `Released ${at + 1} Dec 2026`, text: `notes ${at}`, chosen: at === 1, withdrawn: at === 2 }));

  it("shows the first sections, then all of them on request", () => {
    const onToggle = vi.fn();
    const first = render(<VersionLog label="Changelog" sections={sections} visible={5} expanded={false} onToggle={onToggle} />);
    expect(screen.getAllByText(/^notes/)).toHaveLength(5);
    expect(screen.getByText("3 more not shown")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Show all 8 versions/ }));
    expect(onToggle).toHaveBeenCalled();
    first.unmount();
    render(<VersionLog label="Changelog" sections={sections} visible={5} expanded onToggle={onToggle} />);
    expect(screen.getAllByText(/^notes/)).toHaveLength(8);
    expect(screen.getByRole("button", { name: /Show fewer versions/ })).toBeInTheDocument();
  });

  it("marks the shown version and the withdrawn one with words, not colour alone", () => {
    render(<VersionLog label="Changelog" sections={sections} visible={5} expanded onToggle={() => undefined} />);
    expect(screen.getAllByText("Shown on this page")).toHaveLength(1);
    expect(screen.getAllByText("Withdrawn")).toHaveLength(1);
  });

  it("draws the text of a version as text", () => {
    const { container } = render(<VersionLog label="Changelog" sections={[{ version: "1.0.0", released: "Released 1 Dec 2026", text: "<b>x</b> [link](https://x.y)" }]} visible={5} expanded onToggle={() => undefined} />);
    expect(container.querySelector("b, a")).toBeNull();
    expect(screen.getByText("<b>x</b> [link](https://x.y)")).toBeInTheDocument();
  });
});

describe("the install method", () => {
  it("shows the command with its own Copy, then the steps, the commands among them copyable", () => {
    const onCopy = vi.fn();
    render(
      <InstallMethod
        cli="vth plugins install a/b --version 1.0.0"
        manual={[
          { text: "Copy the folder", command: false },
          { text: "vth plugins list", command: true },
        ]}
        refusal={null}
        copied={null}
        onCopy={onCopy}
      />,
    );
    const method = screen.getByRole("region", { name: "How to install" });
    expect(within(method).getByText("Copy the folder")).toBeInTheDocument();
    const copies = within(method).getAllByRole("button", { name: /Copy/ });
    expect(copies).toHaveLength(2);
    fireEvent.click(copies[0] as HTMLElement);
    expect(onCopy).toHaveBeenCalledWith("vth plugins install a/b --version 1.0.0");
    fireEvent.click(copies[1] as HTMLElement);
    expect(onCopy).toHaveBeenLastCalledWith("vth plugins list");
  });

  it("puts the reason on top and keeps the command", () => {
    render(<InstallMethod cli="vth plugins install a/b" manual={[]} refusal="No prebuilt wheel for linux-aarch64." copied={null} onCopy={() => undefined} />);
    expect(screen.getByRole("note")).toHaveTextContent("No prebuilt wheel for linux-aarch64.");
    expect(screen.getByText("vth plugins install a/b")).toBeInTheDocument();
  });

  it("says Copied for the line that was copied", () => {
    render(<InstallMethod cli="vth x" manual={[]} refusal={null} copied="vth x" onCopy={() => undefined} />);
    expect(screen.getByRole("button", { name: /Copied/ })).toBeInTheDocument();
  });
});

describe("an outside link", () => {
  it("is a link only for an https address, and opens it in a new tab without the opener", () => {
    render(<ExtLink address="https://github.com/EquitySI/vth-community/issues" label="Support" />);
    const link = screen.getByRole("link");
    expect(link).toHaveAttribute("href", "https://github.com/EquitySI/vth-community/issues");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(link).toHaveAccessibleName("Support: github.com/EquitySI/vth-community/issues (opens in a new tab)");
  });

  it("stays as text for anything else an author may write", () => {
    for (const address of ["javascript:alert(1)", "http://x.y", "data:text/html,<b>", "mailto:a@b.c", "https://", "https://x.y/a b", "//x.y", "ftp://x.y"]) {
      expect(isHttps(address)).toBe(false);
      const { container, unmount } = render(<ExtLink address={address} label="Support" />);
      expect(container.querySelector("a")).toBeNull();
      unmount();
    }
    expect(isHttps("https://x.y")).toBe(true);
    expect(isHttps("https://x.y/path?q=1#h")).toBe(true);
  });
});

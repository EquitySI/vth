import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import type { AvatarArt } from "../contract/agents";
import { AVATAR_STYLES } from "../contract/agents";
import { Avatar } from "./avatar";
import { ART_STYLE_NAMES } from "./avatarart";
import { AvatarPicker, MAX_PICTURE_BYTES, generatedArt, pictureProblem } from "./avatarpicker";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const art = (over: Partial<AvatarArt> = {}): AvatarArt => ({ style: 2, seed: "Researcher", tint: null, custom: null, picture: null, ...over });

function Harness({ start = art(), onChange }: { start?: AvatarArt; onChange?: (next: AvatarArt) => void }) {
  const [value, setValue] = useState(start);
  return (
    <>
      <AvatarPicker
        name="Researcher"
        art={value}
        onChange={(next) => {
          setValue(next);
          onChange?.(next);
        }}
      />
      <button type="button">Elsewhere</button>
    </>
  );
}

const trigger = () => screen.getByRole("button", { name: "Change the avatar of Researcher" });

describe("what an avatar may be", () => {
  it("says in words when a file is not an image or is over 2 MB", () => {
    expect(pictureProblem({ name: "a.pdf", type: "application/pdf", bytes: 10 })).toMatch(/not an image/);
    expect(pictureProblem({ name: "a.png", type: "image/png", bytes: MAX_PICTURE_BYTES + 1 })).toMatch(/over 2 MB/);
    expect(pictureProblem({ name: "a.png", type: "image/png", bytes: MAX_PICTURE_BYTES })).toBeNull();
  });

  it("goes back to the generated default and keeps the seed", () => {
    const back = generatedArt(art({ tint: 3, custom: "x", picture: { name: "a.png", zoom: 1, x: 0, y: 0 } }));
    expect(back).toMatchObject({ tint: null, custom: null, picture: null, seed: "Researcher" });
  });

  it("draws the same mark for the same art and a different one for another style", () => {
    const draw = (style: number) => render(<Avatar name="Researcher" size={28} art={art({ style })} />).container.innerHTML;
    expect(draw(2)).toBe(draw(2));
    const marks = new Set(Array.from({ length: AVATAR_STYLES }, (_, style) => draw(style)));
    expect(marks.size).toBe(AVATAR_STYLES);
    expect(ART_STYLE_NAMES).toHaveLength(AVATAR_STYLES);
  });
});

describe("the avatar picker", () => {
  it("has a name for its button and opens on press", () => {
    render(<Harness />);
    expect(trigger()).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(trigger());
    expect(screen.getByRole("dialog", { name: "Avatar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next mark" })).toBeInTheDocument();
  });

  it("steps through the eight styles with the arrows and wraps", () => {
    const seen: number[] = [];
    render(<Harness start={art({ style: AVATAR_STYLES - 1 })} onChange={(next) => seen.push(next.style)} />);
    fireEvent.click(trigger());
    fireEvent.click(screen.getByRole("button", { name: "Next mark" }));
    fireEvent.click(screen.getByRole("button", { name: "Previous mark" }));
    expect(seen).toEqual([0, AVATAR_STYLES - 1]);
  });

  it("picks a background and goes back to Auto", () => {
    const seen: AvatarArt[] = [];
    render(<Harness onChange={(next) => seen.push(next)} />);
    fireEvent.click(trigger());
    fireEvent.click(screen.getByRole("radio", { name: "Tint 3" }));
    expect(seen.at(-1)?.tint).toBe(2);
    fireEvent.click(screen.getByRole("radio", { name: "Follow the name" }));
    expect(seen.at(-1)?.tint).toBeNull();
  });

  it("closes on Escape and gives the focus back to its button", async () => {
    render(<Harness />);
    fireEvent.click(trigger());
    fireEvent.keyDown(screen.getByRole("dialog", { name: "Avatar" }), { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Avatar" })).toBeNull();
    await waitFor(() => expect(trigger()).toHaveFocus());
  });

  it("closes on a press outside", () => {
    render(<Harness />);
    fireEvent.click(trigger());
    fireEvent.pointerDown(screen.getByRole("button", { name: "Elsewhere" }));
    expect(screen.queryByRole("dialog", { name: "Avatar" })).toBeNull();
  });

  it("refuses a pasted file that is not an image, in words, and keeps the picker open", () => {
    render(<Harness />);
    fireEvent.click(trigger());
    const dialog = screen.getByRole("dialog", { name: "Avatar" });
    const file = new File(["x"], "notes.txt", { type: "text/plain" });
    fireEvent.paste(dialog, { clipboardData: { files: [file] } });
    expect(screen.getByText(/not an image/)).toBeInTheDocument();
  });

  it("takes a pasted picture through uploading to the crop step, and Save keeps a mock picture of that name", async () => {
    vi.useFakeTimers();
    const seen: AvatarArt[] = [];
    render(<Harness onChange={(next) => seen.push(next)} />);
    fireEvent.click(trigger());
    const file = new File(["x"], "face.png", { type: "image/png" });
    fireEvent.paste(screen.getByRole("dialog", { name: "Avatar" }), { clipboardData: { files: [file] } });
    expect(screen.getByRole("status")).toBeInTheDocument();
    await act(async () => {
      vi.advanceTimersByTime(1200);
    });
    expect(screen.getByRole("slider", { name: "Zoom" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(seen.at(-1)?.picture).toMatchObject({ name: "face.png" });
  });
});

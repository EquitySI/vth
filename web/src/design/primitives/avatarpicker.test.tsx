import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import type { AvatarArt } from "../contract/agents";
import { AVATAR_STYLES } from "../contract/agents";
import { Avatar } from "./avatar";
import { ART_STYLE_NAMES } from "./avatarart";
import { MAX_SOURCE_BYTES, sourceProblem } from "./avatarimage";
import { AvatarPicker, generatedArt, type AvatarValue } from "./avatarpicker";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const art = (over: Partial<AvatarArt> = {}): AvatarArt => ({ style: 2, seed: "Researcher", tint: null, custom: null, picture: null, ...over });

function Harness({ start = art(), onChange }: { start?: AvatarArt; onChange?: (next: AvatarValue) => void }) {
  const [value, setValue] = useState<AvatarValue>({ art: start, picture: null });
  return (
    <>
      <AvatarPicker
        name="Researcher"
        value={value}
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
    expect(sourceProblem({ type: "application/pdf", size: 10 })).toMatch(/not an image/);
    expect(sourceProblem({ type: "image/png", size: MAX_SOURCE_BYTES + 1 })).toMatch(/over 2 MB/);
    expect(sourceProblem({ type: "image/png", size: MAX_SOURCE_BYTES })).toBeNull();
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
    render(<Harness start={art({ style: AVATAR_STYLES - 1 })} onChange={(next) => seen.push(next.art.style)} />);
    fireEvent.click(trigger());
    fireEvent.click(screen.getByRole("button", { name: "Next mark" }));
    fireEvent.click(screen.getByRole("button", { name: "Previous mark" }));
    expect(seen).toEqual([0, AVATAR_STYLES - 1]);
  });

  it("picks a background and goes back to Auto", () => {
    const seen: AvatarArt[] = [];
    render(<Harness onChange={(next) => seen.push(next.art)} />);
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

  /** A browser that decodes every picture as 400 by 200, and a canvas whose PNG is `png`. */
  function decodes(png = "data:image/png;base64,QUJD") {
    vi.stubGlobal(
      "Image",
      class {
        naturalWidth = 400;
        naturalHeight = 200;
        onload: (() => void) | null = null;
        onerror: (() => void) | null = null;
        set src(value: string) {
          queueMicrotask(() => (value.includes("YnJva2Vu") ? this.onerror?.() : this.onload?.()));
        }
      },
    );
    const drawImage = vi.fn();
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ drawImage } as unknown as null);
    vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue(png);
    return drawImage;
  }
  const paste = (file: File) => fireEvent.paste(screen.getByRole("dialog", { name: "Avatar" }), { clipboardData: { files: [file] } });

  it("reads a pasted picture with its name and a bar, and Save keeps the PNG of the square in the frame", async () => {
    const drawImage = decodes();
    const seen: AvatarValue[] = [];
    render(<Harness onChange={(next) => seen.push(next)} />);
    fireEvent.click(trigger());
    paste(new File(["x"], "face.png", { type: "image/png" }));
    expect(screen.getByRole("status")).toHaveTextContent("face.png");
    fireEvent.change(await screen.findByRole("slider", { name: "Zoom" }), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(seen.at(-1)?.picture).toBe("data:image/png;base64,QUJD");
    // The short side is 200: at two times the square is 100 wide, in the middle.
    expect(drawImage.mock.calls[0]?.slice(1, 5)).toEqual([150, 50, 100, 100]);
    expect(screen.getByRole("group", { name: "Marks" })).toBeInTheDocument();
  });

  it("goes back to the marks on Cancel, while the file is read and in the crop step, and keeps nothing", async () => {
    decodes();
    const seen: AvatarValue[] = [];
    render(<Harness onChange={(next) => seen.push(next)} />);
    fireEvent.click(trigger());
    paste(new File(["x"], "face.png", { type: "image/png" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("group", { name: "Marks" })).toBeInTheDocument();
    paste(new File(["x"], "face.png", { type: "image/png" }));
    await screen.findByRole("slider", { name: "Zoom" });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("group", { name: "Marks" })).toBeInTheDocument();
    expect(seen).toEqual([]);
  });

  it("says in words that a picture the browser cannot decode could not be read", async () => {
    decodes();
    render(<Harness />);
    fireEvent.click(trigger());
    paste(new File(["broken"], "face.png", { type: "image/png" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This picture could not be read. Pick another one.");
  });
});

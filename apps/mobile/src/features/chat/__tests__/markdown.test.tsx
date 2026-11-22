import React from "react";
import { render, fireEvent, waitFor } from "@testing-library/react-native";
import * as Clipboard from "expo-clipboard";
import { MarkdownMessage, parseMarkdownBlocks } from "../markdown";
import { ThemeProvider } from "../../../theme/ThemeProvider";

jest.mock("expo-clipboard", () => ({
  setStringAsync: jest.fn().mockResolvedValue(true),
}));

async function renderWithTheme(component: React.ReactElement) {
  return await render(<ThemeProvider initialMode="light">{component}</ThemeProvider>);
}

describe("MarkdownMessage (Spec 30 Section 6.10.9)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("parses paragraphs, fenced code blocks, and inline code", () => {
    const markdown = `Here is a paragraph with \`inline code\`.

\`\`\`python
def hello():
    return "world"
\`\`\`

Another paragraph after code block.`;

    const blocks = parseMarkdownBlocks(markdown);
    expect(blocks).toHaveLength(3);
    expect(blocks[0]).toEqual({
      type: "paragraph",
      text: "Here is a paragraph with `inline code`.",
    });
    expect(blocks[1]).toEqual({
      type: "code",
      language: "python",
      code: 'def hello():\n    return "world"',
    });
    expect(blocks[2]).toEqual({
      type: "paragraph",
      text: "Another paragraph after code block.",
    });
  });

  it("renders fenced code block with copy button and copies code", async () => {
    const content = `\`\`\`javascript
const x = 42;
console.log(x);
\`\`\``;

    const { getByText, getByTestId } = await renderWithTheme(
      <MarkdownMessage content={content} testID="test-md" />
    );

    expect(getByTestId("code-block")).toBeTruthy();
    expect(getByText("javascript")).toBeTruthy();
    expect(getByText(/const x = 42;/)).toBeTruthy();

    const copyBtn = getByTestId("copy-code-button");
    fireEvent.press(copyBtn);

    expect(Clipboard.setStringAsync).toHaveBeenCalledWith(
      "const x = 42;\nconsole.log(x);"
    );

    await waitFor(() => {
      expect(getByText("Copied!")).toBeTruthy();
    });
  });

  it("renders inline code with monospace styling", async () => {
    const content = "Use `pbt chat send` to message an agent.";
    const { getByTestId, getByText } = await renderWithTheme(
      <MarkdownMessage content={content} testID="test-inline" />
    );

    const inlineElem = getByTestId("inline-code");
    expect(inlineElem).toBeTruthy();
    expect(getByText("pbt chat send")).toBeTruthy();
  });

  it("handles empty or whitespace markdown", async () => {
    const { getByTestId } = await renderWithTheme(
      <MarkdownMessage content="" testID="empty-md" />
    );
    expect(getByTestId("empty-md")).toBeTruthy();
  });

  it("handles unclosed code block during streaming", () => {
    const content = `Partial reply:
\`\`\`python
def foo():`;

    const blocks = parseMarkdownBlocks(content);
    expect(blocks).toHaveLength(2);
    expect(blocks[0].type).toBe("paragraph");
    expect(blocks[1]).toEqual({
      type: "code",
      language: "python",
      code: "def foo():",
    });
  });
});

/** Blocks of a chat message: fenced code and paragraphs (the rule of the phone app's parser). */

export interface CodeBlock {
  type: "code";
  language: string;
  code: string;
}

export interface ParagraphBlock {
  type: "paragraph";
  text: string;
}

export type MarkdownBlock = CodeBlock | ParagraphBlock;

const FENCE = /^```(\w+)?/;

/**
 * Splits a message into fenced code blocks and paragraphs. A paragraph ends at a blank line; a fence
 * that is never closed runs to the end of the message, so a streaming answer renders while it grows.
 */
export function parseMarkdownBlocks(markdown: string): MarkdownBlock[] {
  const blocks: MarkdownBlock[] = [];
  let inCode = false;
  let codeLang = "";
  let codeLines: string[] = [];
  let paragraphLines: string[] = [];

  const flushParagraph = () => {
    const text = paragraphLines.join("\n").trim();
    paragraphLines = [];
    for (const part of text.split(/\n\s*\n/)) {
      const trimmed = part.trim();
      if (trimmed) blocks.push({ type: "paragraph", text: trimmed });
    }
  };

  for (const line of markdown.split(/\r?\n/)) {
    const fence = FENCE.exec(line);
    if (fence && !inCode) {
      flushParagraph();
      inCode = true;
      codeLang = fence[1] ?? "";
      codeLines = [];
    } else if (fence) {
      inCode = false;
      blocks.push({ type: "code", language: codeLang, code: codeLines.join("\n") });
    } else if (inCode) {
      codeLines.push(line);
    } else {
      paragraphLines.push(line);
    }
  }

  if (inCode) {
    blocks.push({ type: "code", language: codeLang, code: codeLines.join("\n") });
  } else {
    flushParagraph();
  }
  return blocks;
}

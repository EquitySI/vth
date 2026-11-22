import React, { useState } from "react";
import { View, Text, StyleSheet, TouchableOpacity, ScrollView } from "react-native";
import * as Clipboard from "expo-clipboard";
import { useTheme } from "../../theme/ThemeProvider";

export interface MarkdownMessageProps {
  content: string;
  testID?: string;
  role?: "user" | "assistant";
}

interface CodeBlock {
  type: "code";
  language: string;
  code: string;
}

interface ParagraphBlock {
  type: "paragraph";
  text: string;
}

type Block = CodeBlock | ParagraphBlock;

export function parseMarkdownBlocks(markdown: string): Block[] {
  const blocks: Block[] = [];
  const lines = markdown.split(/\r?\n/);
  let inCode = false;
  let codeLang = "";
  let codeLines: string[] = [];
  let paragraphLines: string[] = [];

  const flushParagraph = () => {
    if (paragraphLines.length > 0) {
      const text = paragraphLines.join("\n").trim();
      if (text.length > 0) {
        const paragraphs = text.split(/\n\s*\n/);
        for (const p of paragraphs) {
          const trimmed = p.trim();
          if (trimmed.length > 0) {
            blocks.push({ type: "paragraph", text: trimmed });
          }
        }
      }
      paragraphLines = [];
    }
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fenceMatch = line.match(/^```(\w+)?/);
    if (fenceMatch) {
      if (!inCode) {
        flushParagraph();
        inCode = true;
        codeLang = fenceMatch[1] || "";
        codeLines = [];
      } else {
        inCode = false;
        blocks.push({
          type: "code",
          language: codeLang,
          code: codeLines.join("\n"),
        });
        codeLang = "";
        codeLines = [];
      }
    } else if (inCode) {
      codeLines.push(line);
    } else {
      paragraphLines.push(line);
    }
  }

  if (inCode) {
    blocks.push({
      type: "code",
      language: codeLang,
      code: codeLines.join("\n"),
    });
  } else {
    flushParagraph();
  }

  return blocks;
}

function CodeBlockView({ language, code }: { language: string; code: string }) {
  const { colors, typography, spacing } = useTheme();
  const [copied, setCopied] = useState(false);
  const copyTimerRef = React.useRef<ReturnType<typeof setTimeout> | null>(null);

  React.useEffect(() => {
    return () => {
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const handleCopy = async () => {
    try {
      await Clipboard.setStringAsync(code);
      setCopied(true);
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = setTimeout(() => setCopied(false), 2000);
      copyTimerRef.current?.unref?.();
    } catch {
      // Ignore clipboard errors
    }
  };

  return (
    <View
      style={[
        styles.codeBlockContainer,
        {
          backgroundColor: colors.surfaceSubtle,
          borderColor: colors.border,
          marginVertical: spacing.sm,
        },
      ]}
      testID="code-block"
    >
      <View
        style={[
          styles.codeHeader,
          {
            borderBottomColor: colors.border,
            paddingHorizontal: spacing.sm,
            paddingVertical: spacing.xs,
          },
        ]}
      >
        <Text style={[styles.codeLanguage, typography.caption, { color: colors.textSecondary }]}>
          {language || "code"}
        </Text>
        <TouchableOpacity
          onPress={handleCopy}
          accessibilityRole="button"
          accessibilityLabel="Copy code"
          testID="copy-code-button"
          style={[
            styles.copyButton,
            {
              backgroundColor: colors.surface,
              borderColor: colors.border,
              paddingHorizontal: spacing.sm,
              paddingVertical: spacing.xs,
            },
          ]}
        >
          <Text style={[styles.copyButtonText, typography.caption, { color: colors.primary }]}>
            {copied ? "Copied!" : "Copy"}
          </Text>
        </TouchableOpacity>
      </View>
      <ScrollView horizontal showsHorizontalScrollIndicator={true} style={styles.codeScroll}>
        <Text
          selectable={true}
          style={[
            styles.codeText,
            typography.code,
            { color: colors.text, padding: spacing.sm },
          ]}
        >
          {code}
        </Text>
      </ScrollView>
    </View>
  );
}

function ParagraphView({ text }: { text: string }) {
  const { colors, typography, spacing } = useTheme();

  // Split by inline code blocks (`code`)
  const parts = text.split(/(`[^`\n]+`)/g);

  return (
    <Text style={[styles.paragraph, typography.body, { color: colors.text, marginVertical: spacing.xs }]}>
      {parts.map((part, index) => {
        if (part.startsWith("`") && part.endsWith("`") && part.length >= 2) {
          const inlineCode = part.slice(1, -1);
          return (
            <Text
              key={index}
              style={[
                styles.inlineCode,
                typography.code,
                {
                  backgroundColor: colors.surfaceSubtle,
                  color: colors.primary,
                },
              ]}
              testID="inline-code"
            >
              {inlineCode}
            </Text>
          );
        }
        return <React.Fragment key={index}>{part}</React.Fragment>;
      })}
    </Text>
  );
}

export function MarkdownMessage({ content, testID }: MarkdownMessageProps) {
  const blocks = parseMarkdownBlocks(content);

  if (blocks.length === 0) {
    return <Text testID={testID} />;
  }

  return (
    <View style={styles.container} testID={testID}>
      {blocks.map((block, idx) => {
        if (block.type === "code") {
          return <CodeBlockView key={idx} language={block.language} code={block.code} />;
        }
        return <ParagraphView key={idx} text={block.text} />;
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    width: "100%",
  },
  paragraph: {
    lineHeight: 22,
  },
  inlineCode: {
    fontFamily: "monospace",
    paddingHorizontal: 4,
    paddingVertical: 2,
    borderRadius: 4,
  },
  codeBlockContainer: {
    borderWidth: 1,
    borderRadius: 8,
    overflow: "hidden",
  },
  codeHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    borderBottomWidth: 1,
  },
  codeLanguage: {
    fontWeight: "500",
    textTransform: "lowercase",
  },
  copyButton: {
    borderWidth: 1,
    borderRadius: 4,
  },
  copyButtonText: {
    fontWeight: "600",
  },
  codeScroll: {
    maxHeight: 400,
  },
  codeText: {
    fontFamily: "monospace",
  },
});

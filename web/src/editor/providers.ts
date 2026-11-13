import type * as Monaco from "monaco-editor";
import { monaco } from "./monaco";

interface Item {
  label: string;
  kind: string;
  detail?: string;
  documentation?: string;
  insert_text: string;
  insert_text_format?: string;
  sort_text?: string;
}

interface Reply {
  items?: Item[];
  contents?: string;
  signatures?: { label: string; documentation?: string; parameters: string[] }[];
  active_parameter?: number;
}

const KIND: Record<string, Monaco.languages.CompletionItemKind> = {
  function: monaco.languages.CompletionItemKind.Function,
  class: monaco.languages.CompletionItemKind.Class,
  module: monaco.languages.CompletionItemKind.Module,
  variable: monaco.languages.CompletionItemKind.Variable,
  property: monaco.languages.CompletionItemKind.Property,
  field: monaco.languages.CompletionItemKind.Field,
  keyword: monaco.languages.CompletionItemKind.Keyword,
};

export interface EditorContext {
  dataset: () => string | undefined;
}

let controller: AbortController | undefined;

/** Asks the server; a newer request aborts the previous one (Spec 26 section 8.3). */
export async function ask(
  kind: "complete" | "hover" | "signature",
  model: Monaco.editor.ITextModel,
  position: Monaco.Position,
  dataset: string | undefined,
  trigger?: string,
): Promise<Reply | null> {
  controller?.abort();
  controller = new AbortController();
  try {
    const response = await fetch("/api/v1/completions", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        source: model.getValue(),
        line: position.lineNumber,
        column: position.column - 1,
        kind,
        dataset,
        trigger,
      }),
      signal: controller.signal,
    });
    return response.ok ? ((await response.json()) as Reply) : null;
  } catch {
    return null; // aborted or the server is down: show nothing rather than an error
  }
}

export function toSuggestions(
  items: Item[],
  range: Monaco.IRange,
): Monaco.languages.CompletionItem[] {
  return items.map((item) => ({
    label: item.label,
    kind: KIND[item.kind] ?? monaco.languages.CompletionItemKind.Text,
    detail: item.detail,
    documentation: item.documentation ? { value: item.documentation } : undefined,
    insertText: item.insert_text,
    insertTextRules:
      item.insert_text_format === "snippet"
        ? monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet
        : undefined,
    sortText: item.sort_text,
    range,
  }));
}

let registered: Monaco.IDisposable[] = [];

/** Registers completion, hover and signature help for Python once per page. */
export function registerProviders(ctx: EditorContext): void {
  registered.forEach((d) => d.dispose());
  registered = [
    monaco.languages.registerCompletionItemProvider("python", {
      triggerCharacters: [".", "(", '"', "'", ","],
      async provideCompletionItems(model, position) {
        const word = model.getWordUntilPosition(position);
        const range = {
          startLineNumber: position.lineNumber,
          endLineNumber: position.lineNumber,
          startColumn: word.startColumn,
          endColumn: word.endColumn,
        };
        const reply = await ask("complete", model, position, ctx.dataset());
        return { suggestions: toSuggestions(reply?.items ?? [], range) };
      },
    }),
    monaco.languages.registerHoverProvider("python", {
      async provideHover(model, position) {
        const reply = await ask("hover", model, position, ctx.dataset());
        return reply?.contents ? { contents: [{ value: reply.contents }] } : null;
      },
    }),
    monaco.languages.registerSignatureHelpProvider("python", {
      signatureHelpTriggerCharacters: ["(", ","],
      async provideSignatureHelp(model, position) {
        const reply = await ask("signature", model, position, ctx.dataset());
        const sigs = reply?.signatures ?? [];
        if (!sigs.length) return null;
        return {
          value: {
            signatures: sigs.map((s) => ({
              label: s.label,
              documentation: s.documentation,
              parameters: s.parameters.map((p) => ({ label: p })),
            })),
            activeSignature: 0,
            activeParameter: reply?.active_parameter ?? 0,
          },
          dispose() {},
        };
      },
    }),
  ];
}

export interface Diagnostic {
  line: number;
  column: number;
  end_line: number;
  end_column: number;
  severity: string;
  code: string;
  message: string;
  fix?: string | null;
}

const SEVERITY: Record<string, Monaco.MarkerSeverity> = {
  error: monaco.MarkerSeverity.Error,
  warning: monaco.MarkerSeverity.Warning,
  hint: monaco.MarkerSeverity.Hint,
  info: monaco.MarkerSeverity.Info,
};

/** Shows diagnostics as markers in the editor (the Problems panel reads the same list). */
export function setMarkers(model: Monaco.editor.ITextModel, diagnostics: Diagnostic[]): void {
  monaco.editor.setModelMarkers(
    model,
    "vector-trading",
    diagnostics.map((d) => ({
      severity: SEVERITY[d.severity] ?? monaco.MarkerSeverity.Info,
      startLineNumber: d.line,
      startColumn: d.column + 1,
      endLineNumber: d.end_line,
      endColumn: Math.max(d.end_column + 1, d.column + 2),
      message: d.message,
      code: d.code,
    })),
  );
}

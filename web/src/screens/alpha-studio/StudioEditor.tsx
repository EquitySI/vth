import Editor from "@monaco-editor/react";
import type * as Monaco from "monaco-editor";
import { useEffect, useRef } from "react";
import type { Problem } from "../../design/contract/alphas";
import { monaco } from "../../editor/monaco";
import { registerProviders, setMarkers, type Diagnostic } from "../../editor/providers";
import { useResolvedTheme } from "../../lib/theme";

// The editor of Alpha Studio: Monaco, with the completions, hovers and markers of the PC's `editor` commands. It is the one
// part of the screen that is not a design primitive, since the design draws the code read only.
//
// The editor is given the file as it was read and holds the text typed from then on. It is never bound to the text the screen
// keeps: that copy is written back a render late, over newer keys, and the suggestion list closes (#623). So `loaded` changes
// only when the file is read again, and `generation` starts the editor again from it.

export interface StudioEditorProps {
  label: string;
  /** The file as it was read. */
  loaded: string;
  generation: number;
  problems: readonly Problem[];
  /** The line a problem pointed to, to show in the code. */
  chosenLine: number | null;
  /** The dataset whose columns the completions offer. */
  dataset: string | null;
  onText: (text: string) => void;
  onSave: () => void;
  onRun: () => void;
}

/** As many lines as a 1440 x 900 window holds with the checks still in sight under them. */
const LINES = 30;
const LINE_HEIGHT = 19;

export function StudioEditor({ label, loaded, generation, problems, chosenLine, dataset, onText, onSave, onRun }: StudioEditorProps) {
  const theme = useResolvedTheme();
  const editor = useRef<Monaco.editor.IStandaloneCodeEditor | null>(null);
  const latest = useRef({ onSave, onRun, dataset });
  latest.current = { onSave, onRun, dataset };

  useEffect(() => {
    registerProviders({ dataset: () => latest.current.dataset ?? undefined });
  }, []);

  useEffect(() => {
    const model = editor.current?.getModel();
    if (model) {
      // `alphas lint` counts columns from 0 and the screen from 1: the markers take the engine's own.
      setMarkers(
        model,
        problems.map((problem): Diagnostic => ({
          line: problem.line,
          column: problem.column - 1,
          end_line: problem.line,
          end_column: problem.column,
          severity: problem.severity,
          code: problem.code ?? "",
          message: problem.message,
        })),
      );
    }
  }, [problems, generation]);

  useEffect(() => {
    if (chosenLine !== null && editor.current) {
      editor.current.revealLineInCenter(chosenLine);
      editor.current.setPosition({ lineNumber: chosenLine, column: 1 });
      editor.current.focus();
    }
  }, [chosenLine]);

  return (
    <div role="region" aria-label={label} style={{ height: LINES * LINE_HEIGHT, minHeight: 320 }}>
      <Editor
        key={generation}
        height="100%"
        language="python"
        theme={theme === "light" ? "vs" : "vs-dark"}
        // The loaded file, not the text typed: a bound copy is written back a render late, over newer keys.
        value={loaded}
        onChange={(text) => onText(text ?? "")}
        onMount={(ed) => {
          editor.current = ed;
          ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => latest.current.onSave());
          ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => latest.current.onRun());
        }}
        options={{
          minimap: { enabled: false },
          fontSize: 13,
          tabSize: 4,
          scrollBeyondLastLine: false,
          quickSuggestions: { other: true, comments: false, strings: true },
          suggestOnTriggerCharacters: true,
          parameterHints: { enabled: true },
          automaticLayout: true,
        }}
      />
    </div>
  );
}

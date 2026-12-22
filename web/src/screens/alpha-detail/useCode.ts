import { useEffect, useReducer } from "react";
import type { CodeApi } from "../alpha-studio/client";
import { codeReducer, initialCodeLocal, type CheckTab, type CodeLocal } from "../alpha-studio/studioModel";
import { toErrorView, useResource, type Resource } from "../shared/resource";

// The file of the alpha and what Lint and Validate say about it. The file is read with the page, since an error in it turns
// Run off, and read again while the Code tab is open, so an edit in the person's own editor shows by itself.

/** The file is read again this often while the Code tab is open. */
export const CODE_REREAD_MS = 15_000;

export interface CodeModel {
  file: Resource<string>;
  local: CodeLocal;
  onCheck: (check: CheckTab) => void;
  onMoreProblems: () => void;
  onChooseLine: (line: number) => void;
  onLint: () => void;
  onValidate: () => void;
  onClearFailed: () => void;
}

export function useCode(api: CodeApi, name: string, options: { open: boolean; now: () => string; panel?: CheckTab | undefined; dataset: () => Promise<string | null> }): CodeModel {
  const [local, dispatch] = useReducer(codeReducer, options.panel ?? null, initialCodeLocal);
  const file = useResource<string>((signal) => api.read(name, signal), { now: options.now, ...(options.open ? { refreshMs: CODE_REREAD_MS } : {}) });
  const code = file.state.data;

  useEffect(() => {
    if (code === null) {
      return undefined;
    }
    const controller = new AbortController();
    dispatch({ type: "read" });
    api.lint(name, code, controller.signal).then(
      ({ problems }) => {
        if (!controller.signal.aborted) {
          dispatch({ type: "linted", problems, asked: false });
        }
      },
      // The PC may be restarting: the Lint button says what is wrong when it is pressed.
      () => undefined,
    );
    return () => controller.abort();
  }, [api, name, code]);

  const lint = () => {
    if (code === null || local.busy.lint) {
      return;
    }
    dispatch({ type: "started", what: "lint" });
    api.lint(name, code).then(
      ({ problems }) => dispatch({ type: "linted", problems, asked: true }),
      (error: unknown) => dispatch({ type: "failed", what: "lint", error: toErrorView(error) }),
    );
  };

  const validate = () => {
    if (code === null || local.busy.validate) {
      return;
    }
    dispatch({ type: "started", what: "validate" });
    options
      .dataset()
      .then((dataset) => api.validate(name, code, dataset))
      .then(
        (result) => dispatch({ type: "validated", result }),
        (error: unknown) => dispatch({ type: "failed", what: "validate", error: toErrorView(error) }),
      );
  };

  return {
    file,
    local,
    onCheck: (check) => dispatch({ type: "check", check }),
    onMoreProblems: () => dispatch({ type: "moreProblems" }),
    onChooseLine: (line) => dispatch({ type: "chooseLine", line }),
    onLint: lint,
    onValidate: validate,
    onClearFailed: () => dispatch({ type: "clearFailed" }),
  };
}

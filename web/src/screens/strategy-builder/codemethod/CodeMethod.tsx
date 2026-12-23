import { useEffect, useMemo, useReducer, useRef } from "react";
import { errorText } from "../../../api/cli";
import { SLOW_AFTER_MS } from "../../shared/state";
import { useResource } from "../../shared/resource";
import { createCodeMethodApi, type CodeMethodApi } from "./client";
import { CodeMethodView } from "./CodeMethodView";
import { START, codeReducer, type CodeTab } from "./model";

// The code method of the Combine step as a container: loads the templates, sends a check and follows its answer. Every
// look is in CodeMethodView. Nothing here runs a method or saves one (D-124).

export interface CodeMethodProps {
  api?: CodeMethodApi | undefined;
  now?: (() => string) | undefined;
  /** The template chosen first. */
  defaultTemplate?: string | undefined;
}

const nowIso = () => new Date().toISOString();

export function CodeMethod({ api: given, now = nowIso, defaultTemplate = "equal_floor" }: CodeMethodProps) {
  const api = useMemo(() => given ?? createCodeMethodApi(), [given]);
  const { state, retry } = useResource((signal) => api.templates(signal), { now, isEmpty: (items) => items.length === 0 });
  const [model, dispatch] = useReducer(codeReducer, START);
  const opened = useRef(false);
  const templates = state.data;
  useEffect(() => {
    if (opened.current || !templates) {
      return;
    }
    opened.current = true;
    const start = templates.find((template) => template.id === defaultTemplate) ?? templates[0];
    if (start) {
      dispatch({ type: "template", id: start.id, source: start.source });
    }
  }, [templates, defaultTemplate]);

  // A check answered after another template was chosen, or after a second check was sent, is dropped.
  const checkId = useRef(0);
  const send = () => {
    if (model.phase === "checking" || model.source.trim() === "") {
      return undefined;
    }
    const source = model.source;
    const mine = (checkId.current += 1);
    dispatch({ type: "send" });
    const timer = setTimeout(() => dispatch({ type: "slow" }), SLOW_AFTER_MS);
    return api.check(source).then(
      (result) => {
        clearTimeout(timer);
        if (mine === checkId.current) {
          dispatch({ type: "checked", source, result });
        }
      },
      (error: unknown) => {
        clearTimeout(timer);
        if (mine === checkId.current) {
          dispatch({ type: "failed", message: errorText(error) });
        }
      },
    );
  };

  return (
    <CodeMethodView
      templates={state}
      model={model}
      onTemplate={(id) => {
        const chosen = templates?.find((template) => template.id === id);
        if (chosen) {
          checkId.current += 1;
          dispatch({ type: "template", id, source: chosen.source });
        }
      }}
      onTab={(tab: CodeTab) => dispatch({ type: "tab", tab })}
      onSource={(source) => dispatch({ type: "source", source })}
      onCheck={send}
      onLine={(line) => dispatch({ type: "line", line })}
      onMore={() => dispatch({ type: "more" })}
      onRetryTemplates={retry}
    />
  );
}

import { run } from "../../../api/cli";
import { strategiesMethodCheck, type MethodCheck } from "../../../api/strategies";

// What the code method of the Combine step asks: the templates to start from (`strategies method-templates`, text only)
// and the check of a source (`strategies method-check -`, read on stdin and never run). Nothing else: a code method is
// check only (D-124), so there is no run, no save and no assignment.

/** A method written as code to start from: one of the templates, or a built-in written out as code. */
export interface CodeTemplate {
  id: string;
  name: string;
  group: "templates" | "built-in";
  /** One line: what it does. */
  summary: string;
  source: string;
}

export interface CodeMethodApi {
  templates(signal?: AbortSignal): Promise<CodeTemplate[]>;
  check(source: string): Promise<MethodCheck>;
}

export function createCodeMethodApi(): CodeMethodApi {
  return {
    templates: async (signal) => {
      signal?.throwIfAborted();
      const answer = await run<{ items: CodeTemplate[] }>(["strategies", "method-templates"]);
      return answer.items;
    },
    check: (source) => strategiesMethodCheck(source),
  };
}

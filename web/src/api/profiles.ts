/** The `vth` commands of the profiles area: one function per command the UI uses. */
import type { Schemas } from "./client";
import { run } from "./cli";

type Obj = Record<string, unknown>;

export * from "./profiles-types";

// -- profiles ---------------------------------------------------------------------------------

export const profilesList = async () => (await run<{ items: Schemas["ProfileRow"][] }>(["profiles", "list"])).items;

export const validateProfile = (yaml: string) =>
  run<{ valid: boolean; problems: string[]; profile: Obj | null }>(["profiles", "validate", "-"], yaml);

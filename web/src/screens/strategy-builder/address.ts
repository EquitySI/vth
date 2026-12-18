import type { BuilderStep } from "../../design/contract/strategies";
import type { Product } from "./returns";

// The builder's address (Spec 16 section 13.2): the step, the dataset, the profile, the candidates and the fit
// run of the results step; `mode=returns` and its `target` for a Returns view. The other settings stay in the page, and
// the fit run holds them.

export const BUILDER_PATH = "/research/strategies/new";

export const STEPS: readonly BuilderStep[] = ["candidates", "correlation", "combine", "results"];

export interface BuilderPlace {
  step: BuilderStep | null;
  dataset: string | null;
  profile: string | null;
  candidates: string[];
  fit: string | null;
  /** "returns" for a Returns view; null for a strategy, the default. */
  mode?: Product | null | undefined;
  target?: string | null | undefined;
}

export function placeOf(query: URLSearchParams): BuilderPlace {
  const step = query.get("step");
  return {
    step: STEPS.find((known) => known === step) ?? null,
    dataset: query.get("dataset") || null,
    profile: query.get("profile") || null,
    candidates: [...new Set((query.get("candidates") ?? "").split(",").filter(Boolean))],
    fit: query.get("fit") || null,
    // A strategy's address has neither: they are left out, not null.
    ...(query.get("mode") === "returns" ? { mode: "returns" as const } : {}),
    ...(query.get("target") ? { target: query.get("target") } : {}),
  };
}

export const isBare = (place: BuilderPlace) =>
  !place.step && !place.dataset && !place.profile && !place.fit && !place.mode && !place.target && place.candidates.length === 0;

export function addressOf(place: BuilderPlace): string {
  const parts = [
    place.step ? `step=${place.step}` : "",
    place.dataset ? `dataset=${encodeURIComponent(place.dataset)}` : "",
    place.profile ? `profile=${encodeURIComponent(place.profile)}` : "",
    place.candidates.length > 0 ? `candidates=${place.candidates.map(encodeURIComponent).join(",")}` : "",
    place.fit ? `fit=${encodeURIComponent(place.fit)}` : "",
    place.mode === "returns" ? "mode=returns" : "",
    place.mode === "returns" && place.target ? `target=${encodeURIComponent(place.target)}` : "",
  ].filter(Boolean);
  return parts.length > 0 ? `${BUILDER_PATH}?${parts.join("&")}` : BUILDER_PATH;
}

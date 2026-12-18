// What the workers screens draw that the shared primitives do not have yet (UX-10): state chips of a worker and a job,
// a fingerprint to compare by eye, what a scope may and never may do, the placement control and reason line, a log tail
// and the main-only note.
export { AllowList, type AllowListProps } from "./allowlist";
export { Fingerprint, type FingerprintProps } from "./fingerprint";
export { LogPanel, type LogLine, type LogPanelProps } from "./logpanel";
export { MainChip, type MainChipProps } from "./mainchip";
export { MAIN_ONLY_WHY, MainOnlyNote } from "./mainonly";
export { PlacementField, PlacementReason, type PlaceChoice, type PlacementFieldProps, type PlacementReasonProps, type PlacementTone } from "./placement";
export { JOB_STATE_LOOK, JobStateChip, WORKER_STATE_LOOK, WorkerStateChip, type JobChipState, type JobStateChipProps, type WorkerStateChipProps } from "./workerstate";
export { MainLinkBanner, type MainLinkBannerProps } from "./mainlink";

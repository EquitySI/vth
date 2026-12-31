import { Button, CopyCode, Notice, Stack, Text } from "../../../design/primitives";
import { PlacementField, PlacementReason, WORKER_STATE_LOOK, type PlaceChoice } from "../parts";
import { placeOptions, type PlacementModel, type PlacementView } from "./model";
import type { PlacementHandlers } from "./usePlacement";

// "Run on" and the line under it, the same on Optimize and Data download (UX-10 W2): the control, the reason in words,
// the question of ask once, and the refusals (a plugin to install at the worker's own console; a dataset too large for
// the main to send. Any other dataset a worker lacks is a line: the main sends it when the job starts). A download from a source with a login shows only the line: it stays on the
// main. A pure view.

export interface PlacementBlockProps {
  model: PlacementModel;
  view: PlacementView;
  on: PlacementHandlers;
  /** In a toolbar strip: "Run on" inside the control. */
  inline?: boolean | undefined;
  /** The gallery draws the list open. */
  open?: boolean | undefined;
}

function choicesOf(model: PlacementModel): PlaceChoice[] {
  if (!model.options) {
    return [{ value: model.asked, label: model.asked === "auto" ? "Auto" : model.asked, detail: "", disabled: false, chip: null }];
  }
  return placeOptions(model.options).map((row) => ({
    value: row.value,
    label: row.label,
    detail: row.detail,
    disabled: row.disabled,
    chip: row.state ? WORKER_STATE_LOOK[row.state] : null,
  }));
}

export function PlacementBlock({ model, view, on, inline, open }: PlacementBlockProps) {
  const refusal = view.refusal;
  return (
    <Stack gap={2}>
      {view.control ? (
        <Stack direction="row" gap={2} align="center" wrap>
          <PlacementField value={model.asked} choices={choicesOf(model)} onChange={on.onPick} inline={inline} busy={model.options === null && model.failed === null} defaultOpen={open} />
        </Stack>
      ) : null}
      <PlacementReason text={view.reason.text} tone={view.reason.tone} aside={view.reason.aside} choices={view.ask} onChoose={on.onChoose} />
      {refusal && refusal.lack.what === "dataset" ? (
        <Notice tone="danger" title={refusal.text}>
          <Stack direction="row" gap={2}>
            <Button label="Choose another" variant="ghost" size="sm" onPress={on.onChooseAnother} />
          </Stack>
        </Notice>
      ) : null}
      {refusal && refusal.lack.what === "plugin" ? (
        <Notice tone="danger" title={`${refusal.text} Install it at ${refusal.worker}'s own console:`}>
          <Stack gap={2}>
            <CopyCode label="Install command" value={refusal.lack.install} copied={model.copied === refusal.lack.install} onCopy={() => on.onCopy(refusal.lack.what === "plugin" ? refusal.lack.install : "")} />
            <Text size="sm" tone="muted">{`The main refuses to install plugins on a worker. Run it there, then pick ${refusal.worker} again.`}</Text>
            <Stack direction="row" gap={2}>
              <Button label="Choose another" variant="ghost" size="sm" onPress={on.onChooseAnother} />
            </Stack>
          </Stack>
        </Notice>
      ) : null}
    </Stack>
  );
}

/** The line a form's started state carries: where the job runs, and its page. `ended`: the form knows the run is over. */
export function PlacedLine({ model, on, ended = false }: { model: PlacementModel; on: PlacementHandlers; ended?: boolean }) {
  const placed = model.placed;
  if (!placed) {
    return null;
  }
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Text size="sm" announce>{placed.ended || ended ? `Ran on ${placed.where || "the main"}.` : `Running on ${placed.where || "the main"}.`}</Text>
      <Button label="Open job" variant="link" context={placed.job_id} onPress={() => on.onOpenJob(placed.job_id)} />
    </Stack>
  );
}

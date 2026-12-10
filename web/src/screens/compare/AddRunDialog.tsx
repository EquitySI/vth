import type { CompareCandidate } from "../../design/contract/compare";
import { BottomSheet, Button, Checkbox, Dialog, GroupList, Stack, Text, TextField, useDevice } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, plural } from "../shared/format";
import { metricOf, formatReturn } from "../runs/format";
import type { CompareLocal } from "./model";
import { offered } from "./model";

// The Add run dialog: the finished backtests that are not in the chart, ticked up to the room that is left. The phone
// and tablet pick them in a sheet.

const SHOWN = 8;

export interface AddRunDialogProps {
  candidates: readonly CompareCandidate[];
  local: CompareLocal;
  limit: number;
  onSearch: (query: string) => void;
  onPick: (id: string) => void;
  onConfirm: () => void;
  onClose: () => void;
}

export function AddRunDialog({ candidates, local, limit, onSearch, onPick, onConfirm, onClose }: AddRunDialogProps) {
  const now = useNow();
  const app = useDevice().platform === "app";
  const draft = local.picking;
  if (!draft) {
    return null;
  }
  const room = Math.max(0, limit - local.runs.length);
  const all = offered(candidates, local, draft.query);
  const listed = all.slice(0, SHOWN);
  const full = draft.picked.length >= room;
  const intro = `Pick up to ${plural(room, "more run")}: only finished backtests can be compared. This screen draws ${limit} lines at most.`;
  const confirm = draft.picked.length === 0 ? "Add runs" : `Add ${plural(draft.picked.length, "run")}`;
  const warning = full ? <Text tone="warning" size="sm">{`You picked the most this chart takes: ${limit} runs in all. Untick a run to pick another.`}</Text> : null;
  const more = all.length > SHOWN ? <Text size="sm" tone="muted">{`Showing the newest ${SHOWN} of ${formatCount(all.length)}. Search to narrow the list.`}</Text> : null;
  const hintOf = (candidate: CompareCandidate) => {
    const again = local.removed.includes(candidate.id) ? ", removed from this chart" : "";
    return `${formatReturn(metricOf(candidate, "total_return"))} on ${candidate.dataset}, ${formatAgo(candidate.created, now)}${again}`;
  };
  const none = <Text tone="muted">No finished run matches. Clear the search to see the newest ones.</Text>;
  if (app) {
    return (
      <BottomSheet
        title="Add runs to the comparison"
        onClose={onClose}
        search={{ label: "Search by id or alpha", value: draft.query, onChange: onSearch }}
        footer={<Button label={confirm} disabled={draft.picked.length === 0} onPress={onConfirm} />}
      >
        <Text size="sm" tone="muted">{intro}</Text>
        {warning}
        {listed.length === 0 ? (
          none
        ) : (
          <GroupList
            label="Add runs to the comparison"
            rows={listed.map((candidate) => {
              const checked = draft.picked.includes(candidate.id);
              return {
                id: candidate.id,
                title: `${candidate.id} ${candidate.alpha}`,
                wrap: true,
                second: hintOf(candidate),
                pick: { label: `${candidate.id} ${candidate.alpha}`, checked, disabled: !checked && full, onChange: () => onPick(candidate.id) },
              };
            })}
          />
        )}
        {more}
      </BottomSheet>
    );
  }
  return (
    <Dialog
      title="Add runs to the comparison"
      icon="plus"
      onClose={onClose}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={onClose} />
          <Button label={confirm} disabled={draft.picked.length === 0} onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        <Text tone="muted">{intro}</Text>
        <TextField label="Search by id or alpha" icon="search" mono placeholder="Part of a run id or an alpha name" value={draft.query} onChange={onSearch} />
        {warning}
        {listed.length === 0 ? (
          none
        ) : (
          <Stack gap={2}>
            {listed.map((candidate) => {
              const checked = draft.picked.includes(candidate.id);
              return (
                <Checkbox
                  key={candidate.id}
                  label={`${candidate.id} ${candidate.alpha}`}
                  hint={hintOf(candidate)}
                  checked={checked}
                  disabled={!checked && full}
                  onChange={() => onPick(candidate.id)}
                />
              );
            })}
          </Stack>
        )}
        {more}
      </Stack>
    </Dialog>
  );
}

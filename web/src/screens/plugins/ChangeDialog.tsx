import type { ReactNode } from "react";
import type { CatalogTier } from "../../api/plugins";
import { Badge, Button, Card, Checkbox, Dialog, Heading, KeyValue, Notice, Skeleton, Stack, Steps, Text, type StepItem } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { useNow } from "../shared/clock";
import { plural } from "../shared/format";
import {
  NEED_TEXT,
  OWNER_NOTE,
  RUNS_CODE_BANNER,
  STAGE_TEXT,
  WAITING_NOTE,
  addedText,
  canApply,
  cannotDoOf,
  clockText,
  doneTitle,
  isDismissible,
  isExpired,
  mainLabel,
  needsOf,
  permissionText,
  reviewTitle,
  secondsLeft,
  sizeText,
  stagesOf,
  stepText,
  titleOf,
  versionText,
  type ChangeAddress,
  type ChangeFlow,
  type Job,
  type Need,
  type Refusal,
  type Review,
  type Ticks,
} from "./change";
import { displayId, ownerOf, slugOf } from "./model";
import { OwnerBadge } from "./parts/Badges";
import { HostChips, IconLine, Quote } from "./parts/Hosts";

// The change modal (PLG-15, the PLG-05 design): what the person reads before one click changes a plugin. The address
// names the change; `prepare` showed this review; only the main button calls `apply`. Cancel changes nothing. Then the
// stages of the job, and the result, the failure or the refusal.

export interface ChangeDialogProps {
  flow: ChangeFlow;
  address: ChangeAddress;
  /** The installed version, while the review is read. */
  current: string | null;
  tier: CatalogTier | null;
  onClose: () => void;
  onTick: (need: Need, on: boolean) => void;
  onApply: () => void;
  onReviewAgain: () => void;
  /** Open the plugin's own tab. */
  onOpen: (id: string) => void;
}

export function ChangeDialog(props: ChangeDialogProps) {
  const { flow, address } = props;
  const now = useNow();
  const { phase } = flow;
  const review = "review" in phase ? phase.review : null;
  const title = review ? reviewTitle(review) : titleOf({ action: address.action, id: address.id, from: props.current, version: address.version });
  const tone = address.action === "remove" ? "danger" : "default";
  const expired = phase.step === "review" && isExpired(phase.review, now);
  return (
    <Dialog
      title={title}
      tone={tone}
      size="wide"
      onClose={props.onClose}
      dismissible={isDismissible(flow)}
      note={phase.step === "review" ? <ReviewNote review={phase.review} ticks={phase.ticks} expired={expired} /> : undefined}
      actions={<Actions {...props} expired={expired} />}
    >
      {phase.step === "preparing" ? (
        <Skeleton label="Reading the plugin from the repository" shape="detail" rows={5} slow={flow.slow} />
      ) : phase.step === "error" ? (
        <ErrorNotice title="The review could not be read" error={phase.error} onRetry={props.onReviewAgain} retryLabel="Review again" />
      ) : phase.step === "refused" ? (
        <Refused refusal={phase.refusal} />
      ) : phase.step === "job" ? (
        <Progress review={phase.review} job={phase.job} onOpen={props.onOpen} />
      ) : (
        <ReviewBody review={phase.review} ticks={phase.ticks} tier={props.tier} busy={phase.step === "applying"} onTick={props.onTick} />
      )}
    </Dialog>
  );
}

function Actions({ flow, onClose, onApply, onReviewAgain, expired }: ChangeDialogProps & { expired: boolean }) {
  const { phase } = flow;
  switch (phase.step) {
    case "preparing":
    case "error":
      return <Button variant="secondary" label="Cancel" onPress={onClose} />;
    case "refused":
      return (
        <>
          <Button variant="secondary" label="Cancel" onPress={onClose} />
          {phase.refusal.kind === "forbidden" ? null : <Button label="Review again" onPress={onReviewAgain} />}
        </>
      );
    case "job":
      if (phase.job.state === "running") {
        return <Button variant="secondary" label="Keep working in the background" onPress={onClose} />;
      }
      if (phase.job.state === "failed") {
        return (
          <>
            <Button variant="secondary" label="Cancel" onPress={onClose} />
            <Button label="Try again" onPress={onReviewAgain} />
          </>
        );
      }
      return <Button label="Done" onPress={onClose} />;
    case "review":
    case "applying":
      return (
        <>
          <Button variant="secondary" label="Cancel" disabled={phase.step === "applying"} onPress={onClose} />
          {expired ? (
            <Button label="Review again" onPress={onReviewAgain} />
          ) : (
            <Button
              variant={phase.review.action === "remove" ? "danger" : "primary"}
              label={mainLabel(phase.review)}
              busy={phase.step === "applying"}
              disabled={!canApply(phase.review, phase.ticks)}
              onPress={onApply}
            />
          )}
        </>
      );
  }
}

function ReviewNote({ review, ticks, expired }: { review: Review; ticks: Ticks; expired: boolean }) {
  const now = useNow();
  return (
    <Stack gap={1}>
      {expired ? (
        <Text tone="warning" announce>
          This review expired. Review again.
        </Text>
      ) : (
        <Text size="sm" tone="muted">
          {`This review is good for ${clockText(secondsLeft(review, now))}`}
        </Text>
      )}
      {!expired && !canApply(review, ticks) ? (
        <Text size="sm" tone="muted">
          {WAITING_NOTE}
        </Text>
      ) : null}
    </Stack>
  );
}

function ReviewBody({ review, ticks, tier, busy, onTick }: { review: Review; ticks: Ticks; tier: CatalogTier | null; busy: boolean; onTick: (need: Need, on: boolean) => void }) {
  const needs = needsOf(review);
  const tick = (need: Need) => <Checkbox label={NEED_TEXT[need]} checked={ticks[need]} disabled={busy} onChange={(on) => onTick(need, on)} />;
  return (
    <Stack gap={4}>
      {/* What the person must decide comes first, in view before the facts and the long lists. */}
      {needs.includes("runs_code") ? (
        <Stack gap={2}>
          <Notice tone="warning" icon="terminal" title={RUNS_CODE_BANNER}>
            A Python package is code that runs with your rights. Read where it comes from and what it can reach before you go on.
          </Notice>
          {tick("runs_code")}
        </Stack>
      ) : null}
      {needs.includes("yanked") ? (
        <Stack gap={2}>
          <Notice tone="warning" icon="alert" title="Yanked version, chosen on purpose">
            {`The author withdrew ${displayId(review.id)} ${review.to ?? ""}. Install it only if you know why.`}
          </Notice>
          {tick("yanked")}
        </Stack>
      ) : null}
      {review.widened ? <Widened review={review} tick={tick("widened")} /> : null}
      {review.action === "use" ? <Text tone="muted">No download: this version is in the plugin folder already, so this only switches to it.</Text> : null}
      <Stack gap={2}>
        <Facts review={review} tier={tier} />
        <Text size="sm" tone="muted">
          {OWNER_NOTE}
        </Text>
      </Stack>
      {review.action === "remove" ? <Stops /> : <Access review={review} />}
    </Stack>
  );
}

function Facts({ review, tier }: { review: Review; tier: CatalogTier | null }) {
  return (
    <KeyValue
      columns={1}
      items={[
        { label: "Kind", value: review.kind === "js" ? "JS plugin" : "Python package" },
        { label: "Name", value: slugOf(review.id), mono: true },
        {
          label: "Owner",
          value: (
            <Stack direction="row" gap={2} align="center" wrap>
              <Text variant="mono">{ownerOf(review.id) ?? ""}</Text>
              {tier ? <OwnerBadge tier={tier} /> : null}
            </Stack>
          ),
        },
        { label: "Version", value: versionText(review) },
        ...(review.commit === null ? [] : [{ label: "Commit", value: review.commit, mono: true }]),
        ...(review.repo === null ? [] : [{ label: "Repository", value: review.repo, mono: true }]),
        ...(review.action === "remove" || review.action === "use" ? [] : [{ label: "Size", value: `${plural(review.files, "file")}, ${sizeText(review.bytes)}` }]),
        ...(review.host_api === null ? [] : [{ label: "Host API", value: String(review.host_api) }]),
      ]}
    />
  );
}

/** What it can do, what it cannot, where it connects, what it says it sends. */
function Access({ review }: { review: Review }) {
  return (
    <Stack gap={4}>
      <Stack gap={2}>
        <Heading level={3}>What it can do</Heading>
        {review.permissions.length === 0 ? <Text tone="muted">It asks for no permission.</Text> : null}
        {review.permissions.map((permission) => (
          <Stack key={permission} gap={0}>
            <IconLine icon="check" tone="success">
              {permissionText(permission)}
            </IconLine>
            <Text variant="mono" tone="muted">
              {permission}
            </Text>
          </Stack>
        ))}
        {review.kind === "js" ? (
          <>
            <Heading level={3}>What it cannot do</Heading>
            {cannotDoOf(review.permissions).map((line) => (
              <IconLine key={line} icon="close" tone="muted">
                {line}
              </IconLine>
            ))}
          </>
        ) : null}
      </Stack>
      <Stack gap={2}>
        <Heading level={3}>Connects to</Heading>
        {review.connect.length === 0 ? <Text>Nothing: it cannot reach the internet.</Text> : <HostChips label={`${displayId(review.id)} connects to`} origins={review.connect} stacked />}
      </Stack>
      <Stack gap={2}>
        <Heading level={3}>Sends</Heading>
        {review.sends.trim() === "" ? <Text tone="danger">The plugin did not say what it sends, or to whom.</Text> : <Quote by="The plugin's own words, from its manifest">{review.sends}</Quote>}
      </Stack>
      {review.credentials.length > 0 ? (
        <Stack gap={2}>
          <Heading level={3}>Credentials it can read</Heading>
          {review.credentials.map((line) => (
            <IconLine key={line} icon="key" tone="muted">
              {line}
            </IconLine>
          ))}
        </Stack>
      ) : null}
    </Stack>
  );
}

function Widened({ review, tick }: { review: Review; tick: ReactNode }) {
  const added = review.widened;
  if (!added) {
    return null;
  }
  return (
    <Card tone="warning" title="Widened: this update asks for more" headingLevel={3}>
      <Stack gap={3}>
        <Text>{`${review.to ?? "This version"} adds ${addedText(added.permissions.length, added.hosts.length)} that ${review.from ?? "the installed version"} does not have.`}</Text>
        {added.permissions.map((permission) => (
          <Stack key={permission} gap={0}>
            <IconLine icon="plus">{permissionText(permission)}</IconLine>
            <Text variant="mono" tone="muted">
              {permission}
            </Text>
          </Stack>
        ))}
        {added.hosts.length > 0 ? <HostChips label={`${displayId(review.id)} now also connects to`} origins={added.hosts} stacked /> : null}
        {tick}
      </Stack>
    </Card>
  );
}

function Stops() {
  return (
    <Stack gap={2}>
      <Heading level={3}>What stops working</Heading>
      <IconLine icon="close" tone="danger">
        Its own tab, and every place that opens it
      </IconLine>
      <IconLine icon="close" tone="danger">
        Its files in the plugin folder of this PC, every version
      </IconLine>
    </Stack>
  );
}

function Progress({ review, job, onOpen }: { review: Review; job: Job; onOpen: (id: string) => void }) {
  const { request } = job;
  const steps: StepItem[] = stagesOf(job).map((stage) => ({
    id: stage.id,
    label: STAGE_TEXT[stage.id],
    state: stage.state,
    ...(stage.state === "failed" && job.error ? { error: job.error } : {}),
  }));
  return (
    <Stack gap={4}>
      {job.state === "running" ? (
        <Stack direction="row" gap={2} align="center">
          <Badge label="Working" tone="info" dot announce />
          <Text weight="medium" announce>
            {stepText(job)}
          </Text>
        </Stack>
      ) : null}
      {job.state === "succeeded" ? (
        <Notice
          tone="success"
          title={doneTitle({ action: request.action, id: request.id, version: review.to })}
          action={request.action === "remove" ? undefined : { label: "Open", onPress: () => onOpen(request.id), variant: "secondary" }}
        />
      ) : null}
      {job.state === "failed" ? (
        <Notice tone="danger" title={job.stage ? `Failed at: ${STAGE_TEXT[job.stage]}` : "The change failed"}>
          <Stack gap={1}>
            {job.error ? <Text>{job.error}</Text> : null}
            <Text weight="medium">Nothing was changed.</Text>
          </Stack>
        </Notice>
      ) : null}
      <Steps label={`Steps of ${titleOf({ action: request.action, id: request.id, from: review.from, version: review.to })}`} steps={steps} />
      {job.state === "running" ? (
        <Text size="sm" tone="muted">
          It cannot be cancelled while it runs. Closing this window leaves it running: its row shows the step.
        </Text>
      ) : null}
    </Stack>
  );
}

const REFUSED_TITLE: Record<Refusal["kind"], string> = {
  forbidden: "FORBIDDEN: this page cannot change plugins",
  expired: "This review expired",
  stale: "The plugin changed since you reviewed it",
};

function Refused({ refusal }: { refusal: Refusal }) {
  return (
    <Notice tone={refusal.kind === "forbidden" ? "danger" : "warning"} title={REFUSED_TITLE[refusal.kind]}>
      <Stack gap={1}>
        <Text>{refusal.message}</Text>
        <Text weight="medium">Nothing was changed.</Text>
      </Stack>
    </Notice>
  );
}

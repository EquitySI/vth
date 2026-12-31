import type { ReactNode } from "react";
import type { CatalogItem, CatalogTier } from "../../api/plugins";
import { shownName } from "../../design/contract/pluginIds";
import { Button, Card, Checkbox, Dialog, Heading, KeyValue, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { useNow } from "../shared/clock";
import { plural } from "../shared/format";
import {
  BROKER_NOTE,
  OWNER_NOTE,
  REMOVES_NOTE,
  RUNS_CODE_BANNER,
  WAITING_NOTE,
  canApply,
  cannotDoOf,
  clockText,
  isDismissible,
  isExpired,
  kindText,
  mainLabel,
  needText,
  needsOf,
  permissionText,
  reachOf,
  refusedTitle,
  reviewTitle,
  secondsLeft,
  sizeText,
  STOPS_LIMIT,
  stopsOf,
  titleOf,
  versionText,
  workerLabelOf,
  type ChangeAddress,
  type ChangeFlow,
  type Need,
  type Refusal,
  type Review,
  type Ticks,
} from "./change";
import { JobProgress } from "./JobProgress";
import { familyOf, isSettingsFile, ownerOf, slugOf } from "./model";
import { addsFact, RESTART_TEXT } from "./news";
import { PairingBox } from "./PairingBox";
import { pairingAt } from "./pairing";
import { OwnerBadge } from "./parts/Badges";
import { HostChips, HostList, IconLine, Quote } from "./parts/Hosts";
import { ExecutionProfileBody, HarnessAdded, HarnessBody, ProfileBody, ProfileFile, PROGRAM_HOSTS_NOTE, RecipeBody } from "./ReviewBodies";
import { addedText, widenedTitle } from "./widened";

// The change modal (PLG-15, the PLG-05 design): what the person reads before one click changes a plugin. The address
// names the change; `prepare` showed this review; only the main button calls `apply`. Cancel changes nothing. Then the
// stages of the job, and the result, the failure or the refusal. A package, a profile or a dataset on a page that is
// not paired starts with the pairing box (PLG-45) and goes on to the review once the code was right. The owner's mark is
// the first line in every step, and the name in every text follows the same tier.

export interface ChangeDialogProps {
  flow: ChangeFlow;
  address: ChangeAddress;
  /** The installed version, while the review is read. */
  current: string | null;
  /** The catalog item's tier: the mark, and the name in every text; null shows no mark and the full id. */
  tier: CatalogTier | null;
  onClose: () => void;
  onTick: (need: Need, on: boolean) => void;
  onApply: () => void;
  onReviewAgain: () => void;
  /** The command line of the change: the way when the server cannot show a pairing code. */
  cli: string;
  copied: string | null;
  onCopy: (text: string) => void;
  /** Send the typed pairing code, once. */
  onConfirmCode: (code: string) => void;
  /** Ask the server for a new pairing code. */
  onAskCode: () => void;
  /** When this page's pairing ends, for a package, a profile or a dataset; null for a JS plugin. */
  pairedUntil: string | null;
  /** The catalog item, for where an installed profile or dataset is listed. */
  item?: (Pick<CatalogItem, "kind" | "id" | "tier"> & Partial<Pick<CatalogItem, "plugin_kind" | "title" | "adds">>) | null | undefined;
  /** Go to another page of the app (Open its tab, Open Datasets). */
  onGo?: ((address: string) => void) | undefined;
  /** Stop the running job; refused as too late once it installs. */
  onCancelJob?: (() => void) | undefined;
}

export function ChangeDialog(props: ChangeDialogProps) {
  const { flow, address, tier } = props;
  const now = useNow();
  const { phase } = flow;
  const review = "review" in phase ? phase.review : null;
  const title = review ? reviewTitle(review, tier) : titleOf({ action: address.action, id: address.id, kind: props.item ? familyOf(props.item.kind) : null, tier, from: props.current, version: address.version });
  const tone = address.action === "remove" ? "danger" : "default";
  const expired = phase.step === "review" && isExpired(phase.review, now);
  return (
    <Dialog
      title={title}
      tone={tone}
      size="medium"
      onClose={props.onClose}
      dismissible={isDismissible(flow)}
      note={phase.step === "review" ? <ReviewNote review={phase.review} ticks={phase.ticks} expired={expired} pairedUntil={props.pairedUntil} /> : undefined}
      actions={<Actions {...props} expired={expired} />}
    >
      <Stack gap={4}>
        {tier ? (
          <Stack direction="row">
            <OwnerBadge tier={tier} />
          </Stack>
        ) : null}
        <Step {...props} />
      </Stack>
    </Dialog>
  );
}

/** What the step of the flow shows, under the mark. */
function Step(props: ChangeDialogProps) {
  const { flow, tier } = props;
  const { phase } = flow;
  switch (phase.step) {
    case "pairing":
      return <PairingBox pairing={phase.pairing} cli={props.cli} copied={props.copied} onCopy={props.onCopy} onConfirm={props.onConfirmCode} />;
    case "preparing":
      return <Skeleton label="Reading the plugin from the repository" shape="detail" rows={5} slow={flow.slow} />;
    case "error": {
      const title = refusedTitle(phase.error, props.item ? familyOf(props.item.kind) : "js");
      if (title !== null) {
        return (
          <Notice tone="danger" title={title}>
            <Stack gap={1}>
              <Text>{phase.error.message}</Text>
              <Text weight="medium">Nothing was changed.</Text>
            </Stack>
          </Notice>
        );
      }
      return <ErrorNotice title="The review could not be read" error={phase.error} onRetry={props.onReviewAgain} retryLabel="Review again" />;
    }
    case "refused":
      return <Refused refusal={phase.refusal} />;
    case "job":
      return <JobProgress review={phase.review} job={phase.job} item={props.item ?? null} tier={tier} onGo={props.onGo ?? (() => undefined)} />;
    default:
      return <ReviewBody review={phase.review} ticks={phase.ticks} tier={tier} item={props.item ?? null} busy={phase.step === "applying"} onTick={props.onTick} copied={props.copied} onCopy={props.onCopy} />;
  }
}

function Actions({ flow, tier, onClose, onApply, onReviewAgain, onAskCode, onCancelJob, expired }: ChangeDialogProps & { expired: boolean }) {
  const { phase } = flow;
  const now = useNow();
  switch (phase.step) {
    case "pairing": {
      const pairing = pairingAt(phase.pairing, now);
      if (pairing.state === "no_terminal") {
        return <Button label="Close" onPress={onClose} />;
      }
      const again = pairing.state === "expired" || pairing.state === "locked" ? "Ask for a new code" : pairing.state === "failed" ? "Try again" : null;
      return (
        <>
          <Button variant="secondary" label="Cancel" onPress={onClose} />
          {again ? <Button label={again} onPress={onAskCode} /> : null}
        </>
      );
    }
    case "preparing":
    case "error":
      return <Button variant="secondary" label="Cancel" onPress={onClose} />;
    case "refused":
      return (
        <>
          <Button variant="secondary" label="Cancel" onPress={onClose} />
          {phase.refusal.kind === "forbidden" ? null : <Button label={phase.refusal.kind === "unpaired" ? "Pair again" : "Review again"} onPress={onReviewAgain} />}
        </>
      );
    case "job":
      if (phase.job.state === "running") {
        const cancel = phase.job.cancel ?? "open";
        return (
          <>
            {onCancelJob ? (
              <Button
                variant="secondary"
                icon="stop"
                label={cancel === "requested" ? "Cancelling..." : "Cancel the change"}
                busy={cancel === "requested"}
                disabled={cancel === "too_late"}
                onPress={onCancelJob}
              />
            ) : null}
            <Button variant="secondary" label="Keep working in the background" onPress={onClose} />
          </>
        );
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
              label={mainLabel(phase.review, tier)}
              busy={phase.step === "applying"}
              disabled={!canApply(phase.review, phase.ticks)}
              onPress={onApply}
            />
          )}
        </>
      );
  }
}

function ReviewNote({ review, ticks, expired, pairedUntil }: { review: Review; ticks: Ticks; expired: boolean; pairedUntil: string | null }) {
  const now = useNow();
  return (
    <Stack gap={1}>
      {pairedUntil !== null && review.kind !== "js" ? (
        <Text size="sm" tone="muted">
          {`Paired with the terminal: the pairing ends in ${clockText(secondsLeft({ expires_at: pairedUntil }, now))}`}
        </Text>
      ) : null}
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

type Copying = Pick<ChangeDialogProps, "copied" | "onCopy">;

function ReviewBody({ review, ticks, tier, item, busy, onTick, copied, onCopy }: { review: Review; ticks: Ticks; tier: CatalogTier | null; item: ChangeDialogProps["item"]; busy: boolean; onTick: (need: Need, on: boolean) => void } & Copying) {
  const needs = needsOf(review);
  const tick = (need: Need) => <Checkbox label={needText(need, review)} checked={ticks[need]} disabled={busy} onChange={(on) => onTick(need, on)} />;
  return (
    <Stack gap={4}>
      {/* What the person must decide comes first, in view before the facts and the long lists. */}
      {review.action === "remove" ? <LostAccounts review={review} /> : null}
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
            {`The author withdrew ${shownName(review.id, tier)} ${review.to ?? ""}. Install it only if you know why.`}
          </Notice>
          {tick("yanked")}
        </Stack>
      ) : null}
      {review.widened ? <Widened review={review} tier={tier} tick={tick("widened")} /> : null}
      {review.action === "use" ? <Text tone="muted">No download: this version is in the plugin folder already, so this only switches to it.</Text> : null}
      <Stack gap={2}>
        <Facts review={review} tier={tier} item={item} />
        <Text size="sm" tone="muted">
          {OWNER_NOTE}
        </Text>
      </Stack>
      {review.action === "remove" ? <Stops review={review} item={item} /> : <Access review={review} tier={tier} copied={copied} onCopy={onCopy} />}
    </Stack>
  );
}

function Facts({ review, tier, item }: { review: Review; tier: CatalogTier | null; item: ChangeDialogProps["item"] }) {
  const adds = item ? addsFact(item) : null;
  return (
    <KeyValue
      columns={1}
      items={[
        { label: "Kind", value: kindText(review.kind, item) },
        ...(adds === null || review.action === "remove" ? [] : [{ label: "Adds", value: adds }]),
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
        ...(review.market === null ? [] : [{ label: "Market", value: review.market, mono: true }]),
        ...(review.action === "remove" || review.action === "use" || review.files === 0 ? [] : [{ label: "Size", value: `${plural(review.files, "file")}, ${sizeText(review.bytes)}` }]),
        ...(review.host_api === null ? [] : [{ label: "Host API", value: String(review.host_api) }]),
        ...(review.distribution === null ? [] : [{ label: "Distribution", value: review.distribution, mono: true }]),
        ...(review.imports_as === null ? [] : [{ label: "Imports as", value: review.imports_as, mono: true }]),
        ...(review.contract_revision === null ? [] : [{ label: "Contract revision", value: String(review.contract_revision) }]),
      ]}
    />
  );
}

/** What it can do or writes, where it connects, what it says it sends. */
function Access({ review, tier, copied, onCopy }: { review: Review; tier: CatalogTier | null } & Copying) {
  const worker = workerLabelOf(review);
  return (
    <Stack gap={4}>
      {review.kind === "profile" ? <ProfileBody review={review} copied={copied} onCopy={onCopy} /> : null}
      {review.kind === "execution-profile" ? <ExecutionProfileBody review={review} copied={copied} onCopy={onCopy} /> : null}
      {review.harness === null ? null : <HarnessBody review={review} harness={review.harness} />}
      {review.recipe === null ? null : <RecipeBody review={review} recipe={review.recipe} tier={tier} />}
      {review.kind === "js" ? (
      <Stack gap={2}>
        {worker === null ? null : <Notice tone="info" icon="shield" title={worker} />}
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
            {review.permissions.includes("broker.read") ? (
              <Text size="sm" tone="muted">
                {BROKER_NOTE}
              </Text>
            ) : null}
          </>
        ) : null}
      </Stack>
      ) : null}
      <Stack gap={2}>
        <Heading level={3}>Connects to</Heading>
        <HostList label={`${shownName(review.id, tier)} connects to`} hosts={review.connect} reach={reachOf(review.kind)} />
        {review.harness === null ? null : <Text>{PROGRAM_HOSTS_NOTE}</Text>}
      </Stack>
      {isSettingsFile(review.kind) ? null : (
        <Stack gap={2}>
          <Heading level={3}>{review.harness === null ? "Sends" : "What the program sends, and to whom"}</Heading>
          {review.sends.trim() === "" ? (
            <Text tone="danger">{review.kind === "js" || review.kind === "dataset" ? "The plugin did not say what it sends, or to whom." : "The package did not say what it sends, or to whom."}</Text>
          ) : (
            <Quote by={review.kind === "js" ? "The plugin's own words, from its manifest" : review.kind === "dataset" ? "The recipe's own words, from its entry" : "The package's own words, from its manifest"}>{review.sends}</Quote>
          )}
        </Stack>
      )}
      {review.runs_code || review.credentials.length > 0 ? (
        <Stack gap={2}>
          <Heading level={3}>Credentials it can read</Heading>
          {review.credentials.length === 0 ? <Text>None.</Text> : null}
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

function Widened({ review, tier, tick }: { review: Review; tier: CatalogTier | null; tick: ReactNode }) {
  const added = review.widened;
  if (!added) {
    return null;
  }
  const { compared } = added;
  return (
    <Card tone="warning" title={widenedTitle(added)} headingLevel={3}>
      <Stack gap={3}>
        {!compared ? (
          <Text>{`The manifest of ${review.from ?? "the installed version"} cannot be read on this PC. This is all that ${review.to ?? "this version"} asks for:`}</Text>
        ) : addedText(added) === "" ? null : (
          <Text>{`${review.to ?? "This version"} adds ${addedText(added)} that ${review.from ?? "the installed version"} does not have.`}</Text>
        )}
        {added.permissions.map((permission) => (
          <Stack key={permission} gap={0}>
            <IconLine icon={compared ? "plus" : "check"}>{permissionText(permission)}</IconLine>
            <Text variant="mono" tone="muted">
              {permission}
            </Text>
          </Stack>
        ))}
        {added.hosts.length > 0 ? <HostChips label={`${shownName(review.id, tier)} ${compared ? "now also connects to" : "connects to"}`} origins={added.hosts} stacked /> : null}
        {added.credentials.map((field) => (
          <IconLine key={field} icon="key">
            <Text variant="mono" verbatim>
              {field}
            </Text>
          </IconLine>
        ))}
        <HarnessAdded added={added} />
        {tick}
      </Stack>
    </Card>
  );
}

function Stops({ review, item }: { review: Review; item: ChangeDialogProps["item"] }) {
  const file = review.kind === "profile" && item?.adds ? `${item.adds}.yaml` : null;
  return (
    <Stack gap={2}>
      <Heading level={3}>What stops working</Heading>
      {/* Two chats may have one title: the place in the list is the key, so none is dropped. */}
      {stopsOf(review).map((line, at) => (
        <IconLine key={`${at}:${line}`} icon="close" tone="danger">
          {line}
        </IconLine>
      ))}
      {review.stops.length >= STOPS_LIMIT ? <Text tone="warning">{`The PC names at most ${STOPS_LIMIT}: there may be more.`}</Text> : null}
      {file === null ? null : (
        <>
          <Heading level={3}>It deletes</Heading>
          <ProfileFile file={file} />
          <Text tone="muted">{REMOVES_NOTE}</Text>
        </>
      )}
      {["js", "dataset"].includes(review.kind) || isSettingsFile(review.kind) ? null : <Text tone="muted">{RESTART_TEXT}</Text>}
    </Stack>
  );
}

/** The accounts that nothing serves once the package is gone; none is said for a package without one. */
function LostAccounts({ review }: { review: Review }) {
  if (review.accounts_error !== null) {
    return (
      <Notice tone="warning" title="The accounts that use this plugin are not known">
        {review.accounts_error}
      </Notice>
    );
  }
  if (review.accounts.length === 0) {
    return null;
  }
  return (
    <Notice tone="warning" title={`This makes ${plural(review.accounts.length, "account")} unavailable`}>
      <Stack gap={1}>
        {review.accounts.map((key) => (
          <Text key={key} variant="mono">
            {key}
          </Text>
        ))}
        <Text>Their stored credentials stay on this computer until you remove the account on the Accounts page.</Text>
      </Stack>
    </Notice>
  );
}

const REFUSED_TITLE: Record<Refusal["kind"], string> = {
  forbidden: "FORBIDDEN: this page cannot change plugins",
  unpaired: "The pairing of this page ended",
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

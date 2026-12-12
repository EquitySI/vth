import type { TemplateOption } from "../../design/contract/alphas";
import type { ErrorView, ScreenState } from "../../design/contract/common";
import type { MarketSymbols, Universe } from "../../design/contract/universe";
import { Button, Card, ChoiceGroups, CodeView, Columns, Notice, Screen, Skeleton, Stack, Text, TextField, Toolbar } from "../../design/primitives";
import { ErrorText } from "../alphas/parts";
import { UniversePicker } from "../universe-shared/UniversePicker";
import { NAME_LIMIT, NAME_TOKEN, canCreate, groupsOf, nameError, pickedTemplate, symbolCount, type NewAlphaLocal } from "./newAlphaModel";

// S-07, the other half: New alpha (`alphas new`, Spec 16 section 18.7), PC only. A name and a template; the file
// the template writes is shown, with the name in it, before it is made.

export interface NewAlphaContent {
  templates: TemplateOption[];
  /** The names that exist already, so a duplicate is refused before the CLI is asked. */
  names: string[];
}

/** The file `alphas new --show` writes for the name, the template and the data chosen. */
export interface NewAlphaPreview {
  /** `null` until the first answer. */
  code: string | null;
  /** Why the file could not be shown. */
  error: ErrorView | null;
}

export interface NewAlphaViewProps {
  state: ScreenState<NewAlphaContent>;
  /** The markets with their symbol lists, for the Data section: the datasets of this PC and the markets list together. The state is
   * the markets list's, loaded apart from the templates, so a list that cannot be read shows its own error beside the picker and the
   * rest of the screen works. */
  markets: ScreenState<MarketSymbols[]>;
  local: NewAlphaLocal;
  preview: NewAlphaPreview;
  onName: (value: string) => void;
  onTemplate: (value: string) => void;
  onUniverse: (value: Universe) => void;
  /** Go to an address of this app: the download of a dataset. */
  onAddress: (address: string) => void;
  onCreate: () => void;
  onCancel: () => void;
  onRetry: () => void;
  onRetryMarkets: () => void;
}

export function NewAlphaView(props: NewAlphaViewProps) {
  const { state, local } = props;
  const data = state.data;
  if (state.status === "loading") {
    return (
      <Screen title="New alpha" subtitle="Reading the templates">
        <Columns
          ratio="3:2"
          main={<Skeleton label="Loading the templates" shape="rows" rows={6} slow={state.slow} />}
          side={<Skeleton label="Loading the preview" shape="code" />}
        />
      </Screen>
    );
  }
  if ((state.status === "error" && !data) || !data) {
    return (
      <Screen title="New alpha">
        <Notice tone="danger" title="The templates did not load" action={{ label: "Try again", onPress: props.onRetry }} secondaryAction={{ label: "Back to the library", onPress: props.onCancel, variant: "secondary" }}>
          <ErrorText error={state.error} />
        </Notice>
      </Screen>
    );
  }
  const picked = pickedTemplate(data.templates, local);
  const problem = nameError(local.name, data.names);
  const markets = props.markets.data ?? [];
  const ready = canCreate(local, data.names, markets);
  const wanting = [local.name === "" ? "type a name" : null, symbolCount(local.universe, markets) === 0 ? "choose at least one symbol under Data" : null].filter(Boolean).join(" and ");
  return (
    <Screen title="New alpha" subtitle="Creates a file in alphas/ from a template. Write its signal in Alpha Studio next.">
      <Columns
        ratio="3:2"
        main={
          <Stack gap={3}>
            {local.error ? (
              <Notice tone="danger" title="The file was not created">
                <ErrorText error={local.error} />
              </Notice>
            ) : null}
            <Card title="Name">
              <TextField
                label="Name of the alpha"
                mono
                placeholder="gap_fade"
                value={local.name}
                onChange={props.onName}
                suffix=".py"
                maxLength={NAME_LIMIT + 1}
                hint={`Lower-case letters, digits and underscores, starting with a letter. The file is alphas/${NAME_TOKEN}.py.`}
                {...(problem ? { error: problem } : {})}
                autoComplete="off"
              />
            </Card>
            <Card title="Data">
              {props.markets.data ? (
                <Stack gap={3}>
                  {props.markets.status === "error" ? (
                    <Notice tone="danger" title="The markets list did not load" action={{ label: "Try again", onPress: props.onRetryMarkets }}>
                      <ErrorText error={props.markets.error} />
                    </Notice>
                  ) : props.markets.status === "loading" ? (
                    <Text size="sm" tone="muted" announce>Reading the markets list. The datasets of this PC are listed meanwhile.</Text>
                  ) : null}
                  <UniversePicker markets={props.markets.data} value={local.universe} onChange={props.onUniverse} onAddress={props.onAddress} />
                </Stack>
              ) : props.markets.status === "error" ? (
                <Notice tone="danger" title="The markets list did not load" action={{ label: "Try again", onPress: props.onRetryMarkets }}>
                  <ErrorText error={props.markets.error} />
                </Notice>
              ) : (
                <Skeleton label="Loading the markets" shape="rows" rows={3} slow={props.markets.slow} />
              )}
            </Card>
            <Card title="Template">
              <ChoiceGroups
                label="Start from"
                groups={groupsOf(data.templates)}
                value={picked?.id ?? ""}
                onChange={props.onTemplate}
              />
            </Card>
            <Toolbar
              label="New alpha actions"
              start={
                <Stack direction="row" gap={2} align="center" wrap>
                  <Button label="Create alpha" icon="plus" disabled={!ready} busy={local.creating} onPress={props.onCreate} />
                  <Button label="Cancel" variant="ghost" onPress={props.onCancel} />
                </Stack>
              }
            />
            {wanting === "" ? null : <Text size="sm" tone="muted">{`To create the alpha, ${wanting}.`}</Text>}
          </Stack>
        }
        side={
          <Card title="Preview">
            <Stack gap={2}>
              <Text size="sm" tone="muted">{`${local.name === "" ? `alphas/${NAME_TOKEN}.py` : `alphas/${local.name}.py`}, as it will be written.`}</Text>
              {props.preview.code !== null ? (
                <CodeView label="Preview of the new file" code={props.preview.code} visibleLines={26} />
              ) : props.preview.error ? (
                <Notice tone="danger" title="The preview did not load">
                  <ErrorText error={props.preview.error} />
                </Notice>
              ) : (
                <Skeleton label="Loading the preview" shape="code" />
              )}
            </Stack>
          </Card>
        }
      />
    </Screen>
  );
}

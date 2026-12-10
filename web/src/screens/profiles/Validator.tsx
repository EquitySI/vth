import { Button, Dialog, Facts, Notice, Stack, Text, TextArea } from "../../design/primitives";
import { ProblemList } from "./ProblemList";
import { ruleGroups } from "./rules";
import { canValidate, textProblem, type ValidatorState } from "./model";
import { problemCount } from "./format";

// The validator (Spec 16 section 7.4, Spec 07 section 3), a dialog: the YAML of a profile pasted in, every problem
// of it by field, and the rules it reads when it is valid. It only reads: nothing is saved or changed. The result
// sits under the field, so it is on screen as soon as it arrives. (The design takes a file path; the web sends the
// text, as `profiles validate -` does today.)

export interface ValidatorProps {
  validator: ValidatorState;
  onText: (text: string) => void;
  onValidate: () => void;
  onClose: () => void;
}

export function Validator({ validator, onText, onValidate, onClose }: ValidatorProps) {
  const { result, failure } = validator;
  return (
    <Dialog
      title="Check a profile"
      icon="file"
      onClose={onClose}
      actions={<Button label="Done" variant="secondary" onPress={onClose} />}
    >
      <Stack gap={3}>
        <Text tone="muted">Reads the YAML of one profile and lists every problem in it, field by field. It changes nothing.</Text>
        <TextArea
          label="Profile (YAML)"
          mono
          rows={10}
          value={validator.text}
          placeholder={"market_id: my_exchange\ncurrency: USDT\ntimezone: UTC"}
          error={textProblem(validator)}
          onChange={onText}
        />
        <Stack direction="row" gap={2} align="center" wrap>
          <Button
            label="Validate"
            icon="check"
            busy={validator.status === "busy"}
            disabled={validator.status === "busy" || (validator.attempted && !canValidate(validator))}
            onPress={onValidate}
          />
          {validator.status === "busy" ? <Text tone="muted" announce>Reading the profile...</Text> : null}
        </Stack>
        {validator.status === "failed" && failure ? (
          <Notice tone="danger" title="The profile could not be checked">
            {`${failure} Check the text and press Validate again.`}
          </Notice>
        ) : null}
        {validator.status === "done" && result ? (
          result.valid && result.profile ? (
            <Stack gap={3}>
              <Notice tone="success" title="The profile is valid">
                Every rule passed. This is how the engine reads it. Nothing was changed.
              </Notice>
              <Facts groups={ruleGroups(result.profile)} />
            </Stack>
          ) : (
            <Stack gap={3}>
              <Notice tone="danger" title={`The profile is invalid (${problemCount(result)})`}>
                Fix these in the text and press Validate again. Nothing was saved or changed.
              </Notice>
              <ProblemList problems={result.problems} label="Problems, by field" />
            </Stack>
          )
        ) : null}
      </Stack>
    </Dialog>
  );
}

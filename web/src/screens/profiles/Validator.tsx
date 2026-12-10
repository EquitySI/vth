import { Button, Dialog, Facts, Notice, Stack, Text, TextField } from "../../design/primitives";
import { ProblemList } from "./ProblemList";
import { ruleGroups } from "./rules";
import { canValidate, pathProblem, type ValidatorState } from "./model";
import { problemCount } from "./format";

// The validator (Spec 16 section 7.4, Spec 07 section 3), a dialog: a path to a profile file, every problem of
// the file by field, and the rules the file reads when it is valid. It only reads: nothing is saved or changed.
// The result sits under the field, so it is on screen as soon as it arrives.

export interface ValidatorProps {
  validator: ValidatorState;
  onPath: (text: string) => void;
  onValidate: () => void;
  onClose: () => void;
}

export function Validator({ validator, onPath, onValidate, onClose }: ValidatorProps) {
  const { result, failure } = validator;
  return (
    <Dialog
      title="Check a profile file"
      icon="file"
      onClose={onClose}
      actions={<Button label="Done" variant="secondary" onPress={onClose} />}
    >
      <Stack gap={3}>
        <Text tone="muted">Reads one YAML file and lists every problem in it, field by field. It changes nothing.</Text>
        <TextField
          label="Profile file"
          mono
          icon="file"
          value={validator.path}
          placeholder="profiles/my_exchange.yaml"
          error={pathProblem(validator)}
          onChange={onPath}
        />
        <Stack direction="row" gap={2} align="center" wrap>
          <Button
            label="Validate"
            icon="check"
            busy={validator.status === "busy"}
            disabled={validator.status === "busy" || (validator.attempted && !canValidate(validator))}
            onPress={onValidate}
          />
          {validator.status === "busy" ? <Text tone="muted" announce>Reading the file...</Text> : null}
        </Stack>
        {validator.status === "failed" && failure ? (
          <Notice tone="danger" title="The file could not be checked">
            {`${failure} Check the path and press Validate again.`}
          </Notice>
        ) : null}
        {validator.status === "done" && result ? (
          result.valid && result.profile ? (
            <Stack gap={3}>
              <Notice tone="success" title={`${result.path} is valid`}>
                Every rule passed. This is how the engine reads it. Nothing was changed.
              </Notice>
              <Facts groups={ruleGroups(result.profile)} />
            </Stack>
          ) : (
            <Stack gap={3}>
              <Notice tone="danger" title={`${result.path} is invalid (${problemCount(result)})`}>
                Fix these in the file and press Validate again. Nothing was saved or changed.
              </Notice>
              <ProblemList problems={result.problems} label="Problems, by field" />
            </Stack>
          )
        ) : null}
      </Stack>
    </Dialog>
  );
}

import type { ReactNode } from "react";
import type { ProfileRow } from "../../design/contract/profiles";
import { Badge } from "../../design/primitives";

// The words that say what a profile is: built in or the person's own, and valid or not. Each is a word, never a
// colour alone.

export function profileBadges(row: ProfileRow, extra?: ReactNode): ReactNode {
  return (
    <>
      <Badge label={row.builtin ? "Built-in" : "Custom"} quiet />
      {row.valid ? null : <Badge label="Invalid" tone="danger" icon="alert" />}
      {extra}
    </>
  );
}

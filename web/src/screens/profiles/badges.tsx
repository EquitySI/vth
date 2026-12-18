import type { ReactNode } from "react";
import type { ProfileRow } from "../../design/contract/profiles";
import { Badge } from "../../design/primitives";
import { sourceOf } from "./model";

// The words that say what a profile is: built in or the person's own, from a plugin, and valid or not. Each is a word, never a
// colour alone.

export function profileBadges(row: ProfileRow, extra?: ReactNode): ReactNode {
  return (
    <>
      <Badge label={row.builtin ? "Built-in" : "Custom"} quiet />
      {sourceOf(row).tier === "community" ? <Badge label="Community" icon="user" /> : null}
      {row.valid ? null : <Badge label="Invalid" tone="danger" icon="alert" />}
      {extra}
    </>
  );
}

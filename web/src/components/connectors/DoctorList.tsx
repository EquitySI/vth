import type { Check } from "../../api/connectors";
import { Badge } from "../ui";

/** The `doctor` checks: ok or the fix to apply. */
export function DoctorList({ checks }: { checks: Check[] }) {
  return (
    <ul className="flex flex-col gap-1" aria-label="Doctor checks">
      {checks.map((c) => (
        <li key={c.name} className="flex flex-wrap items-baseline gap-2">
          <Badge kind={c.ok ? "up" : "down"}>{c.ok ? "ok" : "fix"}</Badge>
          <span className="font-medium">{c.name}</span>
          <span className="text-muted">{c.detail}</span>
          {!c.ok && c.fix && <span className="text-warn">Fix: {c.fix}</span>}
        </li>
      ))}
    </ul>
  );
}

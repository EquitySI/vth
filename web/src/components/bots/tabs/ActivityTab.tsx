import { useQuery } from "@tanstack/react-query";
import { botsAudit } from "../../../api/bots";
import type { AuditLine } from "../../../api/bots-types";
import { errorText } from "../../../api/cli";
import { Badge, Empty, Loading } from "../../ui";
import type { BotTabProps } from "./index";

export function ActivityTab(_props: BotTabProps) {
  const query = useQuery({
    queryKey: ["bots", "audit"],
    queryFn: () => botsAudit({ limit: 200 }),
  });

  if (query.isLoading) {
    return <Loading label="Loading activity..." />;
  }

  if (query.isError) {
    return (
      <div className="card p-6 border-line bg-panel flex flex-col items-center justify-center gap-3 text-center">
        <p className="text-bad text-sm font-medium whitespace-pre-wrap">
          {errorText(query.error)}
        </p>
        <button
          type="button"
          className="btn"
          onClick={() => void query.refetch()}
        >
          Retry
        </button>
      </div>
    );
  }

  const items = query.data?.items ?? [];

  if (items.length === 0) {
    return <Empty>No activity yet.</Empty>;
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between pb-2 border-b border-line">
        <h2 className="text-sm font-semibold text-fg">Activity Log ({items.length})</h2>
      </div>

      <div className="overflow-x-auto card border-line bg-panel">
        <table className="grid">
          <thead>
            <tr>
              <th className="w-1/5">Time</th>
              <th className="w-1/6">Actor</th>
              <th className="w-1/12">Origin</th>
              <th className="w-1/4">Command</th>
              <th className="w-1/6">Target</th>
              <th className="w-1/12 c">Result</th>
            </tr>
          </thead>
          <tbody>
            {items.map((line: AuditLine, idx: number) => {
              const formattedTime = line.ts
                ? line.ts.slice(0, 19).replace("T", " ")
                : "-";

              return (
                <tr key={`${line.ts}-${idx}`}>
                  <td className="font-mono text-xs text-muted whitespace-nowrap">
                    {formattedTime}
                  </td>
                  <td className="font-mono text-xs text-fg">
                    {line.actor}
                  </td>
                  <td>
                    <span className="badge font-mono text-[11px] capitalize">
                      {line.origin}
                    </span>
                  </td>
                  <td className="font-mono text-xs text-fg">
                    {line.command ?? "-"}
                  </td>
                  <td className="font-mono text-xs text-muted">
                    {line.target ?? "-"}
                  </td>
                  <td className="c">
                    {line.ok ? (
                      <Badge kind="up">ok</Badge>
                    ) : (
                      <Badge kind="down">{line.code ?? "failed"}</Badge>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

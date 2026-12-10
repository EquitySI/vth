import { useState } from "react";
import type { FitMember, StrategyFit } from "../../design/contract/strategies";
import { Button, Card, Columns, Divider, KeyValue, MetricStrip, Stack, Text } from "../../design/primitives";
import { formatReturn } from "../runs/format";
import { formatPercent } from "../shared/format";
import { metricLine } from "./metrics";
import { RESIDUAL_LABEL } from "./series";
import { dayText } from "./words";

/** Members drawn before "Show more". */
export const MEMBERS_PAGE = 10;

function MemberRow({ fit, member }: { fit: StrategyFit; member: FitMember }) {
  const next = fit.next?.members.find((entry) => entry.alpha === member.alpha);
  const late = member.standalone_from && member.standalone_from !== fit.periods.oos?.start;
  return (
    <Columns
      ratio="1:2"
      main={
        <Stack gap={1}>
          <Text weight="bold">{member.alpha}</Text>
          <KeyValue
            columns="line"
            items={[
              { label: "Weight", value: formatPercent(next?.weight, { decimals: 0 }) },
              { label: "Risk share", value: formatPercent(next?.risk_share, { decimals: 0 }) },
              { label: "Contribution", value: formatReturn(member.contribution) },
            ]}
          />
          {late ? <Text size="sm" tone="muted">{`Standalone from ${dayText(member.standalone_from ?? "")}`}</Text> : null}
        </Stack>
      }
      side={<MetricStrip label={`Standalone ${member.alpha}`} items={metricLine(member.standalone)} plain />}
    />
  );
}

/** Each member's weight, risk share, contribution and standalone metrics line, then what the contributions
 * leave over. */
export function MembersTable({ fit }: { fit: StrategyFit }) {
  const [shown, setShown] = useState(MEMBERS_PAGE);
  const members = fit.members.slice(0, shown);
  const left = fit.members.length - members.length;
  const total = fit.metrics?.out_of_sample.total_return ?? null;
  return (
    <Card title="Members" actions={<Text size="sm" tone="muted">Weight and risk share of the next weights; standalone is the member alone, out of sample</Text>} padding={3}>
      <Stack gap={2}>
        {members.map((member) => (
          <Stack key={member.alpha} gap={2}>
            <MemberRow fit={fit} member={member} />
            <Divider />
          </Stack>
        ))}
        {left > 0 ? (
          <Stack direction="row">
            <Button label={`Show ${Math.min(MEMBERS_PAGE, left)} more`} context={`of ${left} members`} variant="secondary" size="sm" onPress={() => setShown(shown + MEMBERS_PAGE)} />
          </Stack>
        ) : null}
        <KeyValue
          columns="line"
          items={[
            { label: RESIDUAL_LABEL, value: formatReturn(fit.residual) },
            { label: "Total return, out of sample", value: formatReturn(total) },
          ]}
        />
      </Stack>
    </Card>
  );
}

import { useNavigate } from "react-router-dom";
import { Button, Card, Grid, Screen, Text, type IconName } from "../design/primitives";
import { hasScreen, useRouteTable } from "../components/workspace/routeTable";

/** The ways into Research's views, and the two things most often started there. */
export const RESEARCH_LINKS: readonly { label: string; icon: IconName; address: string }[] = [
  { label: "Alphas", icon: "flask", address: "/research/alphas" },
  { label: "Runs", icon: "runs", address: "/research/runs" },
  { label: "Optimize", icon: "optimize", address: "/research/optimize" },
  { label: "Strategies", icon: "merge", address: "/research/strategies" },
  { label: "Datasets", icon: "database", address: "/research/datasets" },
  { label: "Profiles", icon: "sliders", address: "/research/profiles" },
  { label: "New alpha", icon: "plus", address: "/research/alphas/new" },
  { label: "Download data", icon: "download", address: "/research/datasets/download" },
];

/** Research's Summary (`/research/summary`), where the section opens: the ways into its views. The summary of the
 * period (its counts and each alpha's latest run) is built on this page by the package that adds `research summary`. */
export function ResearchSummary() {
  const navigate = useNavigate();
  const table = useRouteTable();
  return (
    <Screen title="Research">
      <Card title="Go to">
        <Grid min={150} gap={2}>
          {RESEARCH_LINKS.filter((link) => table.paths.length === 0 || hasScreen(table, link.address)).map((link) => (
            <Button key={link.address} label={link.label} icon={link.icon} variant="secondary" fill onPress={() => navigate(link.address)} />
          ))}
        </Grid>
      </Card>
      <Text tone="muted">Alphas, runs, strategies and the data they read.</Text>
    </Screen>
  );
}

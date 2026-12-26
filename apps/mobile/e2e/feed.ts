// Home.
import { argv } from "../src/api/argv";
import { unwrap } from "../src/api/errors";
import { createHomeApi, HOME_RUNS } from "../src/api/home";
import type { Envelope } from "../src/api/transport";
import type { ConnectorAccounts } from "../src/api/types";
import { check, milestone, type Phone } from "./client";

export async function homeStep({ transport }: Phone, newestRun: string): Promise<void> {
  // Home's three sources as the phone reads them (Spec 30 section 6.10.2), with the app's own API: the live accounts,
  // paper, and the five latest runs, which hold the run the backtest step stored.
  const homeApi = createHomeApi(transport);
  const homeLive = await homeApi.live();
  const rawAccounts = unwrap(
    (await transport.run(argv.connectorsAccounts())) as Envelope<ConnectorAccounts>
  ).accounts;
  check(
    homeLive.map((account) => account.key).join() === rawAccounts.map((account) => account.key).join(),
    "Home's live accounts differ from connectors accounts"
  );
  check(
    homeLive.every((account) => ["live", "ready", "halted", "needs_auth"].includes(account.status)),
    "Home gave an account a status it does not have"
  );
  const homePaper = await homeApi.paper();
  check(
    ["none", "running", "paused", "stopped"].includes(homePaper.state),
    "Home's paper has a state it does not have"
  );
  const homeRuns = await homeApi.recentRuns();
  check(homeRuns.length >= 1 && homeRuns.length <= HOME_RUNS, "Home's latest runs are not one to five");
  check(
    homeRuns.some((run) => run.id === newestRun),
    "Home's latest runs do not hold the run the backtest step stored"
  );
  milestone("home", {
    accounts: homeLive.length,
    paper: homePaper.state,
    runs: homeRuns.length,
    first: homeRuns[0].id,
  });
}

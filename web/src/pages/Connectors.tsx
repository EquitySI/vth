import { useState } from "react";
import { errorText } from "../api/cli";
import { type AccountView, accountStatus, STATUS_KIND, useConnectorAccounts, useConnectors } from "../api/connectors";
import { AccountPanel } from "../components/connectors/AccountPanel";
import { AuthWizard } from "../components/connectors/AuthWizard";
import { ConnectorList } from "../components/connectors/ConnectorList";
import { Page } from "../components/Layout";
import { Badge, Empty, Loading, Modal } from "../components/ui";

/** Connectors: the installed venues, their accounts and one account's detail (Spec 33). */
export function Connectors() {
  const connectors = useConnectors();
  const accounts = useConnectorAccounts();
  const [selected, setSelected] = useState<string | null>(null);
  const [accountKey, setAccountKey] = useState<string | null>(null);
  const [wizard, setWizard] = useState<AccountView | "new" | null>(null);

  const list = connectors.data ?? [];
  const connector = list.find((c) => c.id === (selected ?? list[0]?.id));
  const mine = (accounts.data ?? []).filter((a) => a.connector === connector?.id);
  const account = mine.find((a) => a.key === accountKey);

  return (
    <Page title="Connectors" sub="Live and sandbox venues. Orders are dry runs until you send them live.">
      {connectors.isLoading ? <Loading /> : connectors.isError ? <p className="text-bad" aria-live="polite">{errorText(connectors.error)}</p> : (
        <div className="grid grid-cols-[18rem_16rem_minmax(0,1fr)] gap-4">
          <section aria-label="Connector list"><ConnectorList connectors={list} selected={connector?.id ?? null} onSelect={(id) => { setSelected(id); setAccountKey(null); }} /></section>
          <section aria-label="Accounts" className="flex flex-col gap-2">
            {connector && <button className="btn btn-primary justify-center" onClick={() => setWizard("new")}>Add account</button>}
            {connector && mine.length === 0 && <Empty>No accounts for {connector.name}.</Empty>}
            <ul className="flex flex-col gap-2">
              {mine.map((a) => (
                <li key={a.key}>
                  <button className={`card flex w-full items-center justify-between gap-2 p-3 text-left ${a.key === accountKey ? "border-accent" : ""}`} onClick={() => setAccountKey(a.key)}>
                    <span>{a.account}</span>
                    <Badge kind={STATUS_KIND[accountStatus(a)]}>{accountStatus(a)}</Badge>
                  </button>
                </li>
              ))}
            </ul>
          </section>
          <section aria-label="Detail" className="card min-w-0 p-4">
            {account && connector ? (
              <AccountPanel key={account.key} account={account} connector={connector} onAuthenticate={() => setWizard(account)} onRemoved={() => setAccountKey(null)} />
            ) : <p className="text-muted">Select an account, or add one.</p>}
          </section>
        </div>
      )}
      {wizard && connector && (
        <Modal title={`${wizard === "new" ? "Add" : "Authenticate"} ${connector.name} account`} onClose={() => setWizard(null)} width={520}>
          <AuthWizard connector={connector} existing={wizard === "new" ? undefined : wizard} onFinished={(key) => setAccountKey(key)} />
        </Modal>
      )}
    </Page>
  );
}

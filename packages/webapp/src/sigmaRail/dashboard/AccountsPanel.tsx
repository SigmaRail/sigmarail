/**
 * The accounts on the Dashboard and the Accounts page (issue 1654): one table for both. The
 * Dashboard shows every account under a heading that opens the Accounts page; the page adds a
 * search, a broker filter and each account's count of deployments.
 */
import { Link } from "react-router-dom";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";
import { TryAgainButton } from "../components/TryAgainButton";
import { accountMatches, brokersOf } from "./accountBook";
import { AccountsTable } from "./AccountsTable";
import { setAccountsView, useAccountsView, type Opened } from "./accountsView";
import { exampleAlertWords } from "./exampleDeployment";
import { alertsNeedingWords } from "./performance";
import { useAccounts } from "./useAccounts";

export const EXAMPLE_LABEL = "Example figures";
export const ACCOUNTS_EXAMPLE_LEAD = "Account figures are not available yet, so the accounts, holdings and totals here are examples.";
export const PAPER_NOT_IN_TOTALS = "Paper accounts are not in the totals.";
export const ACCOUNTS_ADDED = "Accounts are added at your brokerage connection, outside Studio, and appear here after the next sync.";
export const NO_ACCOUNT = `No account is connected yet. ${ACCOUNTS_ADDED}`;
export const ACCOUNTS_FAILED = "Your accounts couldn't be loaded.";
const ALL_BROKERS = "all";

const ExampleLabel = () => (
  <span data-testid="example-label" className="ml-auto shrink-0 rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-900">
    {EXAMPLE_LABEL}
  </span>
);

const Quiet = ({ children }: { children: string }) => <p className="border-t px-3 py-1 text-[11px] text-ink-muted">{children}</p>;

export function AccountsPanel({ page, onOpen }: { page: "dashboard" | "accounts"; onOpen: (opened: Opened) => void }) {
  const { accounts, example, failed, retry } = useAccounts();
  const { search, broker } = useAccountsView();
  // The example's alerts are counted in example words, so they are never read as real ones.
  const alertWords = example ? exampleAlertWords : alertsNeedingWords;

  if (failed) {
    return (
      <Card data-testid="accounts-failed" role="alert" className="flex flex-wrap items-center gap-2 px-3 py-2 text-[12px] shadow-none">
        <span>{ACCOUNTS_FAILED}</span>
        <TryAgainButton className="h-10 sm:h-7" onClick={retry} />
      </Card>
    );
  }
  if (accounts.length === 0) {
    return (
      <p data-testid="accounts-none" className="px-1 text-[12px] text-ink">
        {NO_ACCOUNT}
      </p>
    );
  }

  if (page === "dashboard") {
    return (
      <Card data-testid={example ? "example-accounts" : "accounts"} className="overflow-hidden p-0 shadow-none">
        <div className="flex flex-wrap items-center gap-x-1.5 border-b px-3 py-1">
          <h3 className="text-[13px] font-semibold">
            <Link to="../accounts" relative="path" className="inline-flex min-h-10 items-center underline-offset-2 hover:underline sm:min-h-0">
              Accounts ({accounts.length})
            </Link>
          </h3>
          {example ? <ExampleLabel /> : null}
        </div>
        <AccountsTable accounts={accounts} all={accounts} alertWords={alertWords} onOpen={onOpen} />
        <Quiet>{PAPER_NOT_IN_TOTALS}</Quiet>
      </Card>
    );
  }

  const shown = accounts.filter((account) => accountMatches(account, search, broker));
  const words = search.trim();
  return (
    <>
      <p data-testid="accounts-added" className="px-1 text-[11px] text-ink-muted">
        {ACCOUNTS_ADDED}
      </p>
      <Card data-testid={example ? "example-accounts" : "accounts"} className="overflow-hidden p-0 shadow-none">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b px-3 py-1">
          <Input
            type="search"
            value={search}
            onChange={(event) => setAccountsView({ search: event.target.value })}
            placeholder="Account or symbol held"
            aria-label="Search accounts by name or by a symbol held"
            className="h-10 min-w-0 flex-1 text-[12px] sm:h-7 sm:max-w-64 sm:flex-none sm:basis-64"
          />
          <Select value={broker || ALL_BROKERS} onValueChange={(next) => setAccountsView({ broker: next === ALL_BROKERS ? "" : next })}>
            <SelectTrigger aria-label="Broker" className="h-10 w-auto min-w-28 shrink-0 gap-1 text-[12px] sm:h-7">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL_BROKERS}>All brokers</SelectItem>
              {brokersOf(accounts).map((name) => (
                <SelectItem key={name} value={name}>
                  {name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <span className="flex basis-full items-center gap-2 sm:ml-auto sm:basis-auto">
            <span data-testid="accounts-count" aria-live="polite" className="text-[11px] text-ink-muted">
              {words || broker ? `${shown.length} of ${accounts.length} accounts` : ""}
            </span>
            {example ? <ExampleLabel /> : null}
          </span>
        </div>
        {shown.length > 0 ? (
          <AccountsTable accounts={shown} all={accounts} withDeployments alertWords={alertWords} onOpen={onOpen} />
        ) : (
          <div data-testid="accounts-no-match" className="flex flex-wrap items-center gap-2 px-3 py-2 text-[12px]">
            <span>{broker ? `No ${broker} account matches “${words}”.` : `No account matches “${words}”.`}</span>
            <Button type="button" variant="outline" size="sm" className="h-10 sm:h-7" onClick={() => setAccountsView({ search: "" })}>
              Clear search
            </Button>
          </div>
        )}
        <Quiet>{PAPER_NOT_IN_TOTALS}</Quiet>
      </Card>
    </>
  );
}

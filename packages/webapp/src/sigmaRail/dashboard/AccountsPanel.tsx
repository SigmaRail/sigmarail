/**
 * The Accounts page's list (issue 1654): the stored accounts in one table, with a search, a broker
 * filter and when they were last synced. Nothing of a deployed strategy is here.
 */
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";
import { PanelState } from "../components/PanelState";
import { TryAgainButton } from "../components/TryAgainButton";
import { formatDate, formatDateTime } from "../lib/format";
import { accountMatches, brokersOf } from "./accountBook";
import { AccountsTable } from "./AccountsTable";
import { setAccountsView, useAccountsView } from "./accountsView";
import { useAccounts } from "./useAccounts";

export const ACCOUNTS_ADDED = "Accounts are added at your brokerage connection, outside Studio, and appear here after the next sync.";
export const NO_ACCOUNT = `No account is connected yet. ${ACCOUNTS_ADDED}`;
export const ACCOUNTS_FAILED = "Your accounts couldn't be loaded.";
export const SYNC_UNKNOWN = "The time of the last sync is unknown.";
const ALL_BROKERS = "all";

/** When the accounts were last synced and which close values the holdings: never an amount. */
export function syncWords(syncedAt: string | null, pricedOn: string | null): string {
  const synced = syncedAt === null ? SYNC_UNKNOWN : `Last synced ${formatDateTime(syncedAt)}.`;
  return pricedOn === null ? synced : `${synced} Holdings are valued at the close on ${formatDate(pricedOn)}.`;
}

const Quiet = ({ children, testId }: { children: string; testId?: string }) => (
  <p data-testid={testId} className="border-t px-3 py-1 text-[11px] text-ink-muted">
    {children}
  </p>
);

export function AccountsPanel({ onOpen }: { onOpen: (accountId: string) => void }) {
  const { state, accounts, refusal, snapshot_at, priced_on, retry } = useAccounts();
  const { search, broker } = useAccountsView();
  const foot = <Quiet testId="accounts-synced">{syncWords(snapshot_at, priced_on)}</Quiet>;

  if (state === "loading") return <PanelState size="inline" testId="accounts-loading" status={{ kind: "loading", what: "your accounts", onRetry: retry }} />;
  if (state === "failed") {
    return (
      <Card data-testid="accounts-failed" role="alert" className="flex flex-wrap items-center gap-2 px-3 py-2 text-[12px] shadow-none">
        <span>{ACCOUNTS_FAILED}</span>
        <TryAgainButton className="h-10 sm:h-7" onClick={retry} />
      </Card>
    );
  }
  if (state === "refused") {
    return (
      <p data-testid="accounts-refused" className="px-1 text-[12px] text-ink">
        {refusal}
      </p>
    );
  }
  if (accounts.length === 0) {
    return (
      <p data-testid="accounts-none" className="px-1 text-[12px] text-ink">
        {NO_ACCOUNT}
      </p>
    );
  }

  const shown = accounts.filter((account) => accountMatches(account, search, broker));
  const words = search.trim();
  return (
    <>
      <p data-testid="accounts-added" className="px-1 text-[11px] text-ink-muted">
        {ACCOUNTS_ADDED}
      </p>
      <Card data-testid="accounts" className="overflow-hidden p-0 shadow-none">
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
          <span data-testid="accounts-count" aria-live="polite" className="basis-full text-[11px] text-ink-muted sm:ml-auto sm:basis-auto">
            {words || broker ? `${shown.length} of ${accounts.length} accounts` : ""}
          </span>
        </div>
        {shown.length > 0 ? (
          <AccountsTable accounts={shown} all={accounts} onOpen={onOpen} />
        ) : (
          <div data-testid="accounts-no-match" className="flex flex-wrap items-center gap-2 px-3 py-2 text-[12px]">
            <span>{broker ? `No ${broker} account matches “${words}”.` : `No account matches “${words}”.`}</span>
            <Button type="button" variant="outline" size="sm" className="h-10 sm:h-7" onClick={() => setAccountsView({ search: "" })}>
              Clear search
            </Button>
          </div>
        )}
        {foot}
      </Card>
    </>
  );
}

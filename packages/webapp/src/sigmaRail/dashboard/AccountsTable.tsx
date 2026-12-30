/**
 * The accounts table of the Accounts page (issue 1654): one row an account, pinned accounts
 * first. It is built on Studio's table parts, not DataTable, to keep the pin beside the name.
 */
import { useId, useState } from "react";
import { Pin } from "lucide-react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@sb/webapp-core/components/ui/table";
import { AboutButton } from "../components/About";
import { formatAxisDate, formatDate, formatNumber, formatPercent } from "../lib/format";
import { HIDDEN, ownMoney, usePrivate } from "../lib/privacy";
import { accountFigures, brokerOf, realAccounts, sortAccounts, type Account, type AccountFigures, type AccountSortField } from "./accountBook";
import { keyOf, nextSort, setAccountsView, useAccountsView } from "./accountsView";

export const UNKNOWN = "Unknown";
const SIGNED = { digits: 1, sign: "always" } as const;
const or = (value: number | null, words: (value: number) => string, missing = UNKNOWN) => (value === null ? missing : words(value));
const share = (part: number | null, whole: number | null) => (part !== null && whole !== null && whole > 0 ? part / whole : null);

type Column = {
  field: AccountSortField;
  label: string;
  about: string | null;
  /** Shown at phone width; the others are in the opened account. */
  phone?: boolean;
  /** What a row shows; `whole` is the real accounts' total, which Share is a share of, and `newest` the table's newest session. */
  cell: (figures: AccountFigures, whole: number | null, newest: string | null) => string;
};

/** A row's own session date, short, when it is older than the table's newest: its figure is of another day. */
export function olderSession(own: string | null, newest: string | null): string {
  if (own === null || newest === null || own >= newest) return "";
  return ` · ${own.slice(0, 4) === newest.slice(0, 4) ? formatAxisDate(own, 0) : formatDate(own)}`;
}

/** The session a row's return starts from, short, when earlier sessions are left out of it. */
export function returnFrom(from: string | null, last: string | null): string {
  if (from === null) return "";
  return ` · since ${last !== null && from.slice(0, 4) === last.slice(0, 4) ? formatAxisDate(from, 0) : formatDate(from)}`;
}

/** The newest stored session is often not today, so no figure is called today's. */
export const LAST_SESSION = "Last session";

const TOTAL: Column = {
  field: "total",
  label: "Total",
  about: "The account's value: its positions plus its cash.",
  phone: true,
  cell: (figures) => or(figures.total, (value) => ownMoney(value, { digits: 0 })),
};
const SHARE: Column = {
  field: "total",
  label: "Share",
  about: "The account's value as a share of all your real-money accounts. A paper account reads Paper.",
  phone: true,
  // A value that is stored but has no share to stand for it is hidden, not unknown.
  cell: (figures, whole) => (figures.total === null ? UNKNOWN : or(share(figures.total, whole), (value) => formatPercent(value, { digits: 1 }), HIDDEN)),
};
const FIGURES: Column[] = [
  { field: "holdings", label: "Holdings", about: "How many stocks and funds the account holds.", cell: (figures) => formatNumber(figures.holdings) },
  {
    field: "invested",
    label: "Invested",
    about: "The value of all positions, long plus short, as a share of Total. Above 100% means the account is borrowing.",
    cell: (figures) => or(figures.invested, (value) => formatPercent(value, { digits: 1 })),
  },
  {
    field: "today",
    label: LAST_SESSION,
    about: "The change in value on the latest session stored for the account, in percent, not counting deposits and withdrawals.",
    phone: true,
    cell: (figures, _whole, newest) => `${or(figures.today, (value) => formatPercent(value, SIGNED))}${olderSession(figures.last_session, newest)}`,
  },
  { field: "yield", label: "Yield", about: "A year of dividends at each holding's current rate, as a share of Total.", cell: (figures) => or(figures.yield, (value) => formatPercent(value, { digits: 1 })) },
  { field: "since_start", label: "Return", about: "Return since the account's first session here, or since the date shown when earlier daily values don't match the account's records. Deposits and withdrawals are not counted. It reads Unknown while the latest daily value can't be confirmed from the account's records.", cell: (figures) => `${or(figures.since_start, (value) => formatPercent(value, SIGNED))}${returnFrom(figures.return_from, figures.last_session)}` },
  { field: "spy", label: "SPY", about: "SPY's return over the same dates.", cell: (figures) => or(figures.spy, (value) => formatPercent(value, SIGNED)) },
];
/** The figures an opened account shows at phone width, where the table keeps only Total and Last session. */
export const ACCOUNT_FIGURES = FIGURES;

const quiet = (extra: boolean) => (extra ? "" : "hidden sm:table-cell");
const CELL = "whitespace-nowrap px-1.5 py-0.5 sm:px-2.5 text-right font-mono tabular-nums text-ink";

export function AccountsTable({
  accounts,
  all,
  onOpen,
}: {
  /** The rows to show, after any search or filter. */
  accounts: Account[];
  /** Every account, so a share is of all real accounts whatever the search shows. */
  all: Account[];
  onOpen: (accountId: string) => void;
}) {
  const hidden = usePrivate();
  const { sort, pinned } = useAccountsView();
  const [about, setAbout] = useState<string | null>(null);
  const aboutId = useId();
  const columns = [hidden ? SHARE : TOTAL, ...FIGURES];
  // The newest session any account has: a row last valued before it shows its own date.
  const newest = all.reduce<string | null>((latest, account) => {
    const own = accountFigures(account).last_session;
    return own !== null && (latest === null || own > latest) ? own : latest;
  }, null);
  // One real account with no value makes the total unknown, so no account has a share of it:
  // a share of the accounts that happen to have a value would be read as a share of them all.
  const realTotal = realAccounts(all).reduce<number | null>((sum, account) => {
    const total = accountFigures(account).total;
    return sum === null || total === null ? null : sum + total;
  }, 0);
  const aboutText = columns.find((column) => column.label === about)?.about;

  const header = (field: AccountSortField, label: string, hasAbout: boolean, phone: boolean, right: boolean) => {
    const sorted = sort.field === field;
    return (
      <TableHead
        key={label}
        aria-sort={sorted ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}
        className={`h-auto whitespace-nowrap px-1.5 py-0 sm:px-2.5 text-[10px] font-semibold uppercase tracking-wider text-ink-faint ${quiet(phone)} ${field === "name" ? "sticky left-0 z-[1] bg-muted" : ""}`}
      >
        <span className={`flex items-center gap-0.5 ${right ? "justify-end" : ""}`}>
          <button
            type="button"
            aria-label={`Sort by ${label}`}
            onClick={() => setAccountsView({ sort: nextSort(sort, field) })}
            className={`inline-flex h-10 items-center gap-1 uppercase tracking-wider hover:text-ink sm:h-7 ${sorted ? "font-extrabold text-accent" : ""}`}
          >
            {label}
            {sorted ? <span aria-hidden className="text-[9px]">{sort.direction === "asc" ? "▲" : "▼"}</span> : null}
          </button>
          {hasAbout ? <AboutButton what={label} open={about === label} controls={aboutId} onToggle={() => setAbout((was) => (was === label ? null : label))} /> : null}
        </span>
      </TableHead>
    );
  };

  return (
    <div data-testid="accounts-table">
      {aboutText ? (
        <p id={aboutId} data-testid="about-text" className="border-b px-3 py-1 text-[11px] text-ink-muted">
          {aboutText}
        </p>
      ) : null}
      <Table className="w-full border-collapse text-left text-[11px] leading-tight">
        <TableHeader>
          <TableRow className="border-b border-line bg-muted/70 hover:bg-muted/70">
            {header("name", "Account", false, true, false)}
            {columns.map((column) => header(column.field, column.label, column.about !== null, column.phone === true, true))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {sortAccounts(accounts, sort, pinned).map((account) => {
            const isPinned = pinned.includes(account.account_id);
            const pinWords = isPinned ? `Unpin ${account.name}` : `Pin ${account.name} to the top`;
            const broker = brokerOf(account);
            return (
              <TableRow key={account.account_id} data-testid="account-row" onClick={() => onOpen(account.account_id)} className="cursor-pointer border-b border-line/70 hover:bg-surface-sunk/80">
                <TableCell className="sticky left-0 z-[1] bg-background px-1.5 py-0.5 sm:px-2.5">
                  <span className="flex items-center gap-1">
                    <button
                      type="button"
                      aria-label={pinWords}
                      title={pinWords}
                      aria-pressed={isPinned}
                      onClick={(event) => {
                        event.stopPropagation();
                        setAccountsView({ pinned: isPinned ? pinned.filter((id) => id !== account.account_id) : [...pinned, account.account_id] });
                      }}
                      className={`inline-flex h-10 w-7 shrink-0 items-center justify-center hover:text-ink sm:h-6 sm:w-6 ${isPinned ? "text-accent" : "text-ink-faint"}`}
                    >
                      <Pin aria-hidden className="h-3.5 w-3.5" fill={isPinned ? "currentColor" : "none"} />
                    </button>
                    <span className="flex min-w-0 flex-col items-start sm:flex-row sm:items-baseline sm:gap-1.5">
                      <Button
                        type="button"
                        variant="link"
                        size="sm"
                        data-open-key={keyOf("account", account.account_id)}
                        onClick={(event) => {
                          event.stopPropagation();
                          onOpen(account.account_id);
                        }}
                        className="h-auto min-h-10 justify-start whitespace-normal p-0 text-left text-[12px] font-semibold sm:min-h-0 sm:whitespace-nowrap"
                      >
                        {account.name}
                      </Button>
                      {broker ? <span className="whitespace-nowrap text-[11px] text-ink-muted">{broker}</span> : null}
                    </span>
                  </span>
                </TableCell>
                {columns.map((column) => (
                  <TableCell key={column.label} className={`${CELL} ${quiet(column.phone === true)}`}>
                    {account.paper && column === SHARE ? "Paper" : column.cell(accountFigures(account), realTotal, newest)}
                  </TableCell>
                ))}
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}

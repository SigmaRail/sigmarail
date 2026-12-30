# SigmaRail — Transparent Strategy Testing and Trading

SigmaRail is an open-source platform for researching U.S. stocks, testing trading
strategies on historical data, and trading them automatically. It is built to be fully
transparent: a strategy is a document you can read rule by rule, and every calculation
SigmaRail makes is in open-source code. Its interfaces support both user and agentic
interaction: you can work directly in SigmaRail Studio, or through an AI agent connected
to SigmaRail MCP. Both reach the same screens, strategies, and results, and the
calculations behind them.

The aim is one platform that runs on your own workstation, in the cloud, or scaled up
to a large cluster, and that takes a strategy from a first idea to live trading.

SigmaRail is built on ClickHouse, a database designed for analyzing large amounts of
data. ClickHouse is where technical and fundamental data from different sources is
standardized, and where the mathematics is expressed: the SQL that combines the sources,
aggregates them, and calculates each indicator.

## What SigmaRail is built on, and how far along it is

SigmaRail joins two established open-source systems, the ClickHouse database and
QuantConnect's LEAN trading engine, with its own strategy language, application, and
tools. The lists below start at the data and work up to what you use. Each feature has
one of four labels:

- **Working**: in use on the project's own installation.
- **Integration not tested**: the parts are built and tested separately, but there is no
  recorded run from start to finish with the rest of SigmaRail.
- **Not connected**: ClickHouse or LEAN can already do this, but SigmaRail doesn't use it
  yet.
- **Planned**: not built yet.

### Data, in ClickHouse

| Feature | Progress |
| --- | --- |
| Loading daily prices, fundamentals, and company details from Sharadar | Working |
| A nightly update that loads new data and recalculates the figures that depend on it | Working |
| History as it was known at the time: prices as traded, fundamentals by filing date, and, from December 2026 only, sector and industry | Working |
| A record of what each table is calculated from, so a change in the data or the SQL rebuilds only what it affects | Working |
| Optional five-minute stock bars from Alpaca | Working |
| ClickHouse on a different machine from the rest of SigmaRail | Working |
| One database spread over several servers. [ClickHouse can copy tables between servers and split them across servers](https://clickhouse.com/docs/architecture/cluster-deployment); SigmaRail sets up its tables for a single server. | Not connected |

### Calculations, in SQL

| Feature | Progress |
| --- | --- |
| Technical indicators, fundamental growth and ratios, and rankings against other stocks | Working |
| Market conditions, such as trend and the share of stocks above their moving averages | Working |
| Screens on any past date in the data, and a daily history of each stored screen: how many stocks it held, their sectors, and their average return | Working |
| Returns of a screen's stocks group by group, such as by sector, size, or growth and value | Planned |

### Strategy language

| Feature | Progress |
| --- | --- |
| Strategies as documents with five parts: universe, alpha, portfolio, risk, and execution. A strategy with errors can be saved but not run. | Working |
| Schemas and reference documents generated from the language's own definitions | Working |
| Backtests that trade at the open or at the close | Working |
| Timing an entry or exit within the day on five-minute bars | Planned |
| Options, futures, and currencies. [LEAN supports them](https://www.quantconnect.com/docs/v2/writing-algorithms/securities/asset-classes); SigmaRail strategies buy U.S. stocks and funds only. | Not connected |

### Backtesting and trading engine, on LEAN

[LEAN](https://github.com/QuantConnect/Lean) itself brings an event-driven engine, which
steps through history in time order, as well as
[scheduled runs](https://www.quantconnect.com/docs/v2/writing-algorithms/scheduled-events),
live trading, and connections to brokers. This list shows what SigmaRail has added to it
and how much of it SigmaRail uses.

| Feature | Progress |
| --- | --- |
| Backtests that charge the trading costs set for each run | Working |
| LEAN reading prices, splits, and dividends directly from ClickHouse | Working |
| SigmaRail's five parts running inside LEAN, with a record of the rule behind each order | Working |
| A connection to Alpaca, using [SigmaRail's copy](https://github.com/SigmaRail/Lean.Brokerages.Alpaca) of QuantConnect's Alpaca brokerage. SigmaRail's tests run it against a stand-in for Alpaca. | Integration not tested |
| Paper trading at the open: SigmaRail starts, watches, and stops LEAN, which decides each trading day and places orders in a simulated account that it keeps itself, with no broker. It can't be started yet, because some of the work isn't finished. | Integration not tested |
| Paper trading at the close | Planned |
| Trading with real money. [LEAN can trade a live Alpaca account](https://www.lean.io/docs/v2/lean-cli/live-trading/brokerages/alpaca); SigmaRail runs every deployment in a simulated account. | Not connected |
| Other brokers. [LEAN connects to many](https://www.lean.io/docs/v2/lean-cli/live-trading/brokerages); SigmaRail is set up for Alpaca only. | Not connected |

### Application service

| Feature | Progress |
| --- | --- |
| Workspaces with their own members and permissions, which keep strategies with every revision, screens, and results | Working |
| A queue that checks each backtest request, runs it, and stores its results | Working |
| Approvals before paper trading: a finished backtest of the strategy's exact version with its trading costs stated, and a Validator review that accepted that version or, if anyone rejected it, the workspace owner's override of each rejection. Paper trading needs no Risk sign-off | Integration not tested |
| A daily list of trades for a person to place by hand | Planned |

### User and agent interfaces

| Feature | Progress |
| --- | --- |
| SigmaRail Studio: screens, charts, watchlists, market conditions, strategy editing, and backtest review | Working |
| SigmaRail Studio's pages for starting and watching paper trading. They record a start, but nothing runs yet | Integration not tested |
| SigmaRail MCP: agents research stocks, run screens, write strategies, and backtest them | Working |

### Running it

| Feature | Progress |
| --- | --- |
| The whole application on one workstation, with Docker Compose. The customized LEAN engine is a published image; the other images are built locally. | Working |
| Automated tests on GitHub, including LEAN backtests on synthetic data | Working |
| A simple install on a new machine. Today it takes [manual work](#run-the-studio-application). | Planned |
| Running in the cloud, or spreading the application and its backtests over a cluster | Planned |

## Study stocks and market conditions over time

Run a screen on historical dates to see which stocks met your criteria on each date.
Track when stocks entered or left the list as their prices and indicators changed.
For example, screen for stocks above rising long-term moving averages with strong
relative strength, then follow which stocks continued to qualify through a market
decline and recovery.

The formulas for SigmaRail's indicators and screening metrics are in its
[SQL files](src/sigmarail/sql/schema). You can trace a figure to its source fields,
reproduce a calculation, or recreate a screen from another trading system and test it
against your own historical data. Some figures, such as market capitalization and the
price-to-earnings ratio, arrive already calculated by the data provider. SigmaRail
stores those as supplied, so their formulas are the provider's.

## Use your screens in trading strategies

Use the same expression language to define stock screens and strategy rules. A screen
sets which stocks are eligible to trade on each date of a backtest. Strategy rules say
when to buy or sell, how much to hold, and when to reduce or exit a position. Backtest
the strategy, compare runs, and review simulated orders, fills, returns, and drawdowns.

SigmaRail's customized version of QuantConnect LEAN runs backtests using historical
prices and volume from ClickHouse. Before a backtest starts, SigmaRail records the
stocks the screen selected on each date, and the strategy chooses new stocks only from
that record.

Paper trading, which uses pretend cash, isn't available yet. Some of the work isn't
finished, and its [integration is not yet tested](#what-sigmarail-is-built-on-and-how-far-along-it-is)
in a real trading session. Once a strategy's backtest has been reviewed and approved, a person
can ask for a start in Studio. Studio records the request, but nothing runs. When paper trading
is ready, LEAN is meant to run the strategy each trading day in a simulated account that it keeps
itself. No order goes to a broker; Alpaca is to supply only prices. Studio is meant to show the
deployment's status, its number of open positions, each day's orders, and any alerts.

## Work with AI agents

SigmaRail MCP connects AI agents to the platform and describes its datasets,
expressions, and tools to them as they work. An agent can run screens, write and edit
strategies, submit and compare backtests, and read what a strategy decided on each day.
It edits the same strategy document you see in Studio, so you can review or change its
work there. Only a person can start a deployment; an agent can ask for one to be stopped.

## User guide

The [user guide](docs/guide/README.md) shows how to use SigmaRail Studio and SigmaRail MCP,
from screening stocks to paper trading. It is being written; its
[glossary](docs/guide/glossary.md) defines the terms Studio uses.

## Get started

The commands below install SigmaRail's data and screening tools. They do not start
Studio's web application.

### Install

Requires Python 3.10 or newer.

```bash
git clone https://github.com/SigmaRail/sigmarail.git
cd sigmarail
python3 -m venv .venv
.venv/bin/python -m pip install -e 'packages/sigmarail-spec[build,test]' -e '.[dev]' -e './studio[dev]'
```

### Connect data and build the screening tables

You need a running ClickHouse server and a data source whose terms permit your
intended use. SigmaRail does not provide market data, provider accounts, API
credentials, or data licenses. The core database schema currently follows
Sharadar's data format. If you have a Sharadar subscription, its importer can
download your data into the ClickHouse instance you configure. Sharadar is one
external source option; SigmaRail is not affiliated with or endorsed by it.

1. Copy `config.yaml.example` to SigmaRail's user configuration directory and add
   your ClickHouse connection details and, if you choose Sharadar, your own
   Sharadar API key. The default directory is
   `~/.config/sigmarail` on Linux, `~/Library/Application Support/sigmarail` on macOS,
   or `%APPDATA%\sigmarail` on Windows. Keep credentials private; do not commit them.
2. Preview the schema plan with `.venv/bin/sigmarail-schema`.
3. Apply the schema with `.venv/bin/sigmarail-schema --apply`.
4. Install Studio's database tables with `.venv/bin/sigmarail-studio-schema`.
5. Download and load Sharadar data with `.venv/bin/sigmarail-load --download`.
6. Build derived screening tables with `.venv/bin/sigmarail-populate --metrics all`.

For isolated testing, pass `--mode test` to the supported commands; SigmaRail
protects the configured production database from test-mode writes. The schema
command is read-only unless you pass `--apply`. See the
[optional data modules](docs/OPTIONAL_DATA_MODULES.md) documentation for
integrations that define schema but do not yet include provider loaders.

### Run the Studio application

The checked-in Compose setup is currently configured for the SigmaRail development
Mac. It expects local environment files, existing Postgres and Redis volumes, a
native ClickHouse service, and a mounted LEAN workspace. It is not yet a portable
one-command install for a clean machine. See the
[local Docker runtime guide](docs/PRIMARY_DOCKER_RUNTIME.md) for its requirements
and start/update commands.

## How SigmaRail is implemented

The canonical, versioned data and strategy contract is maintained in
[`packages/sigmarail-spec`](packages/sigmarail-spec/README.md). Its release and downstream
dependency process is documented in [Spec releases](docs/SPEC_RELEASES.md).

The Python package loads data, manages the database schema, calculates screening
metrics, and provides a read-only query interface. The current core schema includes 13
Sharadar source tables and derived data. See the [field
inventory](spec/lineage-manifest.json), [query API](docs/QUERY_API.md), and [lineage
scope](docs/LINEAGE_SCOPE.md) for technical details.

### Data providers and storage

SigmaRail can store data in the ClickHouse instance configured by the user;
ClickHouse is a data store, not a data provider. The provider names below identify
upstream sources and integrations, not partnerships, recommendations, or endorsements.
Each provider controls its own access and license terms.

| Source | Role in SigmaRail | Access and integration |
| --- | --- | --- |
| [Sharadar](https://sharadar.com/) | Data used by core tables, including end-of-day stock and fund prices, fundamentals, and securities reference data. | The optional importer uses a Sharadar API key supplied by the user and writes to the user's ClickHouse database. Users must obtain a license that permits their intended use. See [prices](https://sharadar.com/prices), [fundamentals](https://sharadar.com/fundamentals), [API docs](https://sharadar.com/docs/intro), and [Sharadar's terms](https://sharadar.com/terms). SigmaRail provides no Sharadar account, key, data, or license. |
| [Alpaca Market Data](https://docs.alpaca.markets/us/v1.1/docs/about-market-data-api) | Optional five-minute stock bars. | The optional importer uses credentials and feed entitlements supplied by the user. See [feed notes](docs/ALPACA_INTRADAY.md) and Alpaca's terms. |
| [AAII Investor Sentiment Survey](https://www.aaii.com/sentimentsurvey) | Weekly investor-sentiment readings. Tables only: no importer here yet. | Access to complete historical data is subject to AAII's terms and membership. |
| [Dolt earnings dataset](https://www.dolthub.com/repositories/post-no-preference/earnings) | Street EPS consensus and reported actuals. Tables only: no importer here yet. | The public dataset is under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/); that does not grant a Zacks or Nasdaq product license. |
| [Yahoo Finance](https://finance.yahoo.com/) | Intended source for ETF holdings and sector weights. Tables only: no importer here yet. | Access is subject to [Yahoo's terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html); this is not a licensed market-data feed. |
| [FRED](https://fred.stlouisfed.org/) | Public macroeconomic series. | The importer reads FRED's public CSV endpoint; use remains subject to FRED's terms. |

Integration status varies: a provider listed here or a schema for its data does
not mean SigmaRail provides access, a subscription, or a data license. Where an
importer is available, it makes requests using credentials supplied by the user
and stores the result in the user's configured environment. The user is
responsible for obtaining required rights and managing downloaded data—including
storage, retention, access, and deletion—under the provider's terms. Do not
redistribute provider data through SigmaRail unless the applicable provider
license expressly permits it. See [optional data modules](docs/OPTIONAL_DATA_MODULES.md)
for the current schema and integration boundaries.

The customized version of LEAN that SigmaRail runs is in its
[own repository](https://github.com/SigmaRail/Lean).

The scheduled data updater is an optional Docker service. Its setup and credential
handling are described in [`scripts/README.md`](scripts/README.md). It is separate
from the backtest worker and does not start or modify ClickHouse.

## Tests

Run database-free checks with `.venv/bin/python -m pytest`. For ClickHouse-backed
integration tests, run `.venv/bin/python -m pytest --sigmarail-clickhouse`; this
requires Docker and uses synthetic data in a disposable test database. It does not
use Sharadar data. See the test configuration and fixtures in `tests/` for details.

## License and copyright

Original SigmaRail code is Copyright © 2026 Mark Diggory and is licensed under
the [Apache License, Version 2.0](LICENSE). The license grants permission to use,
modify, and distribute the code under its terms; it does not transfer copyright
ownership. Third-party and vendored components retain their own copyright notices
and license terms. Most of `packages/` is derived from the
[AppTension SaaS Boilerplate](https://github.com/apptension/saas-boilerplate)
(MIT). [NOTICE](NOTICE) lists every third-party component with its paths, and
[`licenses/`](licenses) holds their license texts. NOTICE also explains the
distinction between the code license and third-party data.

The Apache license applies to SigmaRail code only. It does not grant rights to
third-party datasets, provider APIs, credentials, or trademarks. Provider data
and services are not included with SigmaRail. Users must obtain any required
provider subscription and license directly, confirm that it permits their
intended personal, professional, or organizational use, and follow its
conditions for storage, retention, display, derived data, and redistribution.
Listing a provider or including an optional integration does not imply
affiliation, endorsement, or that a particular provider plan permits a particular
use of SigmaRail.

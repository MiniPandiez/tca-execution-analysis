# Transaction Cost Analysis (TCA) on Equity Executions

[![CI](https://github.com/MiniPandiez/tca-execution-analysis/actions/workflows/ci.yml/badge.svg)](https://github.com/MiniPandiez/tca-execution-analysis/actions/workflows/ci.yml)

A transaction cost analysis review, built in **SQL** and **Python**, on one synthetic trading day:
**400 parent orders** from 3 clients, worked as **16,600 child fills** across 3 venues and 6 symbols,
measured against **140,400** quotes and market prints.

It answers the questions a TCA review with a client starts from:

- How much did each order cost against the **arrival price** (implementation shortfall) and against **interval VWAP**?
- How much did the client pay to **cross the spread**, and how much did passive orders earn?
- Did the price move against the client right after a fill (**markouts**, a sign of adverse selection)?
- How do costs change with **order size**, **strategy**, **venue** and **client**?

The output is a written review ([`reports/tca_report.md`](reports/tca_report.md)) and an Excel workbook
([`reports/tca_review.xlsx`](reports/tca_review.xlsx)) with summary sheets, charts and every order.

> **All data is synthetic.** The symbols, venues and clients are made up. This is a learning project, not
> a model of any real market.

## Why synthetic data, and how the results are checked

With real data you never know the true cost, so you can't tell whether the analysis is right. Here the
simulator plants three known effects, and the tests check that the analysis finds each of them:

| Planted effect | What the analysis finds (seed 7) |
|---|---|
| Aggressive fills pay the far side of the quote; passive fills earn the near side; midpoint fills pay nothing | Effective spread: **+33.2 bps** aggressive, **-4.9 bps** passive, **0.0 bps** midpoint |
| Market impact grows with the square root of order size | Aggressive fill cost rises from **+14.9 bps** (orders under 0.5% of daily volume) to **+38.6 bps** (2-5%) |
| Passive fills on Venue B arrive just before the price moves against the client | 30-second markout **-3.8 bps** on Venue B vs **+2.2 bps** on Venue A (Welch t = -25.5, across orders) |

There is also a **control test**: with adverse selection switched off, the gap between the venues
disappears (under 1.5 bps). That checks the analysis isn't finding an effect that isn't there.

## Key findings from the sample review

1. **Venue B's passive fills are not as cheap as they look.** They earn the same spread as Venue A, but the
   price then moves against the client, so 30 seconds later they are about 6 bps worse.
   *Suggestion:* send passive orders to Venue A or the midpoint book, then re-run the review.
2. **Large orders pay more to trade aggressively.** For orders above 2% of daily volume, a slower schedule
   or lower participation rate should cut impact.
3. **Arrival price and VWAP tell different stories.** Aggressive orders cost +19.0 bps against arrival but
   +12.6 bps against interval VWAP, so a review should show both.
4. **Client 2 had the highest shortfall** (+14.2 bps, standard error 3.0). Its strategy mix explains only
   part of that, so order timing and symbols are the next things to check.

## How each number is calculated

Side is +1 for a buy and -1 for a sell. A positive number means the client paid more than the benchmark.

| Metric | Formula |
|---|---|
| Implementation shortfall | side x (average fill price - arrival mid) / arrival mid |
| Interval VWAP slippage | side x (average fill price - market VWAP while the order worked) / VWAP |
| Effective spread | 2 x side x (fill price - mid at the fill) / mid |
| Markout at *h* seconds | side x (mid *h* seconds later - fill price) / fill price |
| Participation | client's filled shares / market volume while the order worked |

Order results are weighted by notional value and fill results by shares. The significance test for
markouts uses one average per order, because fills from the same order are not independent.

## How it works

```
tca/simulate.py   synthetic quotes, market prints, parent orders and child fills (seeded, repeatable)
tca/db.py         SQLite schema with constraints and indexes; the TCA metrics as SQL queries
tca/metrics.py    the same metrics again in pandas, group summaries, significance test, findings
tca/report.py     Markdown review and Excel workbook (formatted sheets and bar charts)
tca/__main__.py   command line: simulate -> load -> query -> report
```

The fill and order metrics are written **twice**: once as SQL joins (quotes matched to each fill, and
market prints aggregated over each order's window) and once in pandas with a different method (index
lookups and cumulative sums). The tests require both to agree on every row.

## Run it

```bash
pip install -r requirements.txt
python -m tca --seed 7 --orders 400 --out reports      # about 3 seconds
python -m tca --db tca.db                              # also keep the SQLite database to query yourself
python -m pytest -q                                    # 24 tests
```

## Tests

- **Hand-checked examples** (run against both SQL and pandas): spread, markouts, shortfall, VWAP,
  participation and % of daily volume on a tiny dataset worked out on paper.
- **Data checks**: every order is fully filled inside its window; the database rejects invalid rows.
- **SQL vs pandas** on two full simulated days.
- **Planted effects** are found on two seeds, and the control test finds no effect when none is planted.
- **Report**: the command line writes the Markdown review, the workbook (six sheets, two charts) and the database.

CI runs the tests on Python 3.11-3.13, rebuilds the sample review and fails if it no longer matches the
committed copy.

## Limits

- One simulated day; real TCA uses months of data and controls for volatility and market conditions.
- Impact here is temporary (prices do not stay moved after the order), and orders are always fully filled.
- The VWAP tape excludes the client's own fills.

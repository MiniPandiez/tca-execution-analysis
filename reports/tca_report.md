# Transaction Cost Analysis Review

Synthetic data, seed 7: 400 parent orders from 3 clients, 16,600 child fills across 3 venues and 6 symbols, over one trading day. Costs are in basis points (bps); a positive number means the client paid more than the benchmark.

## Key findings

- Spread cost by fill type: aggressive fills paid +33.2 bps, passive fills earned -4.9 bps and midpoint fills cost +0.0 bps (effective spread, share-weighted).
- Adverse selection: 30-second markouts on passive fills averaged -3.8 bps on Venue B versus +2.2 bps on Venue A (Welch t = -25.5 across 319 and 341 orders). Passive fills on Venue B tend to happen just before the price moves against the client, which cancels much of the spread they appear to save.
- Size: aggressive fills cost +14.9 bps for orders under 0.5% of daily volume and +38.6 bps for orders of 2-5%, so market impact grows with order size. Shortfall per order is noisier, because prices also drift while an order works.
- Strategy: shortfall was +19.0 bps for Aggressive, +5.6 bps for Balanced and -3.6 bps for Passive orders; against interval VWAP the gap was +12.6, +5.2 and +1.5 bps.
- Clients: Client 2 had the highest shortfall (+14.2 bps, standard error 3.0). 42% of its orders used the Aggressive strategy, versus 37% for the other clients, which explains only part of the gap; order timing and symbol mix are the next things to check.

## Suggested next steps

- Send passive child orders to Venue A or the midpoint book rather than Venue B, then re-run this review to confirm that 30-second markouts improve.
- For orders above 2% of daily volume, use a lower participation rate or a longer schedule, since the impact cost of crossing the spread grows with order size.
- Report results against both arrival price and interval VWAP: a strategy can beat VWAP while still costing more than the price when the order arrived.

## By size

| size_bucket | orders | notional_cad | shortfall_bps | shortfall_se_bps | vwap_slippage_bps | median_participation | aggressive_spread_bps |
|---|---|---|---|---|---|---|---|
| < 0.5% ADV | 180 | 27,001,229 | 0.66 | 1.35 | 2.29 | 0.10 | 14.92 |
| 0.5-1% ADV | 62 | 27,219,819 | 8.45 | 3.69 | 3.95 | 0.10 | 20.13 |
| 1-2% ADV | 65 | 57,245,735 | 11.06 | 3.98 | 5.71 | 0.10 | 27.19 |
| 2-5% ADV | 93 | 180,844,747 | 8.71 | 4.86 | 8.85 | 0.15 | 38.56 |

## By strategy

| strategy | orders | notional_cad | shortfall_bps | shortfall_se_bps | vwap_slippage_bps | median_participation |
|---|---|---|---|---|---|---|
| Aggressive | 154 | 122,638,439 | 19.03 | 1.99 | 12.64 | 0.25 |
| Balanced | 121 | 80,098,219 | 5.60 | 2.70 | 5.19 | 0.10 |
| Passive | 125 | 89,574,872 | -3.63 | 3.35 | 1.46 | 0.05 |

## By client

| client | orders | notional_cad | shortfall_bps | shortfall_se_bps | vwap_slippage_bps | median_participation |
|---|---|---|---|---|---|---|
| Client 1 | 135 | 93,315,737 | 0.24 | 2.71 | 7.22 | 0.10 |
| Client 2 | 128 | 104,661,458 | 14.17 | 2.99 | 8.17 | 0.10 |
| Client 3 | 137 | 94,334,336 | 10.09 | 2.35 | 6.01 | 0.10 |

## By venue

| venue | liquidity | fills | shares | eff_spread_bps | markout_5s_bps | markout_30s_bps | markout_60s_bps |
|---|---|---|---|---|---|---|---|
| Midpoint M | midpoint | 2,754 | 1,378,600 | 0.00 | 0.01 | -0.10 | -0.11 |
| Venue A | aggressive | 4,004 | 2,011,000 | 33.09 | -16.54 | -16.52 | -16.45 |
| Venue A | passive | 2,936 | 1,472,600 | -4.89 | 2.43 | 2.43 | 2.40 |
| Venue B | aggressive | 3,990 | 2,003,600 | 33.29 | -16.62 | -16.49 | -16.40 |
| Venue B | passive | 2,916 | 1,462,200 | -4.87 | 1.37 | -3.79 | -3.88 |

## How each number is calculated

- **Implementation shortfall** = side x (average fill price - mid price when the order arrived) / arrival mid.
- **Interval VWAP slippage** = side x (average fill price - market VWAP while the order was working) / VWAP.
- **Effective spread** = 2 x side x (fill price - mid at the fill) / mid. Negative means the fill earned the spread.
- **Markout at h seconds** = side x (mid h seconds later - fill price) / fill price. Negative means the price moved against the client after the fill.
- Order results are weighted by notional value; fill results are weighted by shares.
- The market tape used for VWAP does not include the client's own fills.

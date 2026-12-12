# S4 — Trend / MA200 as entry gate and portfolio brake

Status: `SPECCED` | Index: [strategies.md](strategies.md) | Metrics: [metrics-kpis.md](metrics-kpis.md)

## Thesis

Using the 200-day moving average (Faber 2007) works as a **crash filter and drawdown brake**,
not as a standalone return enhancer. Separating per-name trend confirmation from an index-level
exposure brake provides a second independent defence against severe bear markets alongside the
fundamental quality filter.

## KPIs and rules

- **KPI:** daily adjusted close vs. trailing 200-session moving average (`ma200`, available in
  `selected_company_prices.parquet` and on benchmark `IVV`).
- **Application 1 — Per-name entry gate:** require all-green fundamentals **plus** price above
  or *reclaiming* its MA200. Below-MA200 triggers a watchlist state, never a buy.
- **Application 2 — Portfolio-level brake:** de-risk aggregate equity exposure (pause new buys
  or reduce target allocation) when the broad index (`IVV`) breaks below its 200-day MA.

## Notes

- MA200 timing is materially less reliable on individual stocks than on broad indices because
  idiosyncratic noise causes frequent whipsaws.
- The per-name entry gate is already used in `growth@v1` ([S10](s10-emerging-leaders-growth.md));
  the portfolio-level index brake is not yet wired into the portfolio simulator.

## Simulation results

Not yet simulated as a standalone overlay or portfolio-level brake. Per-name MA200 entry gating
is partially exercised inside `growth@v1`
([S10 simulation results](s10-emerging-leaders-growth.md#simulation-results)).

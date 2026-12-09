# Growth (S10 emerging leaders)

Status: `growth@v1` frozen 2026-12-09. Not yet validated. Strategy S10 in
[strategies.md](../../strategies/strategies.md). Definition in
[strategy_definitions.py](../../../src/stock_analysis/strategies/strategy_definitions.py);
scoring in [score_strategy_sessions.py](../../../src/stock_analysis/strategies/score_strategy_sessions.py).

## Thesis

Growth holds that the companies worth owning early are those whose revenue is growing fast in
the filings, whose gross economics are strong, and whose price trend confirms that the market
is starting to agree. Long-run returns are highly concentrated in a few stocks (Bessembinder
2018). The aim is not to predict them. It is to own a broad set of credible, self-funding
growers while their growth is visible and their trend is intact, and to let the winners run.

It is a stock picker separate from Quality: Quality favours mature profitability and missed
most of 2017–2021's fast growers on purpose (see S10). The two scores are never blended (S1).

## Expected behaviour and failure modes

- **Behaviour:** enters names in the top decile of the growth score that pass the gates. Exits
  after 21 consecutive sessions below the 50th percentile, or on a severe red flag. Because
  momentum weighs 30%, a falling price lowers the score and can trigger an exit; there is no
  separate MA200 exit.
- **Momentum crashes:** momentum fails abruptly at market turning points (Daniel & Moskowitz
  2016). 2017–2021 had no prolonged bear market; the 2022+ holdout is the real test.
- **Multiple compression:** v1 has no valuation input. Expensive growers can enter and stay in
  while rates rise.
- **Accruals and asset growth:** high accruals and fast asset growth predict lower returns on
  average (Sloan 1996; asset-growth anomaly). v1 ignores the accruals, DSO, inventory and
  goodwill flags; whether that helps growers or just admits weaker earnings is untested.
- **Crowding:** a top-decile growth and momentum name is often already popular.
- **Hindsight:** the weights were set after the 2017–2021 winners were known (S10 findings).
  Round numbers were used and no result was read before freezing, but the choice of inputs is
  not free of that knowledge.

## Versions

| Version | Frozen | Change and reason |
|---|---|---|
| `v1` | 2026-12-09 | Initial version, from the S10 findings on `mvp-2017-2021`. |

### v1 definition

| Setting | Value |
|---|---|
| Score inputs and weights | TTM revenue growth (`revenue_trend_rolling_12_months`) 0.35, 12-1 price momentum 0.30, gross profitability 0.15, revenue acceleration 0.10, FCF-margin trend 0.10. Each is a percentile rank within sector and session; a missing input gets 0.5. |
| Eligible | Non-null momentum and at least 3 of the 4 fundamental inputs. |
| Entry gates | TTM revenue growth ≥ 10%; TTM operating cash flow > 0; price above its MA200. They block entering and buying, never force a sale. |
| Universe | Raw close ≥ USD 5; market cap ≥ USD 300M; 63-session median dollar volume ≥ USD 1M; latest filing ≤ 180 days old. |
| `enter` | `score_percentile` ≥ 0.90, gates pass, no severe red flag. |
| Exit | `score_percentile` < 0.50 for 21 consecutive sessions. |
| Veto | Only `beneish_m_score_flag`, `altman_z_score_flag`, `cfo_ni_divergence_flag`: each blocks buying and forces a sale. The other four red flags are ignored. |
| Opportunity rule | As Quality/QVM (FCF yield ≥ own 3-year 80th percentile), plus the gates. Used only by the `wait` policies; it is a value rule and conflicts with the thesis, so `wait` runs are a comparison, not the intended use. |

Not in v1 (need new data): distance from the 52-week high, industry momentum, EV-based
valuation, R&D intensity, segment revenue.

## Evidence status

Not yet validated. LIMITED retrospective research: today's universe, restated fundamentals, not
point-in-time, survivorship not controlled, pre-tax. First simulation:
[portfolio-simulation.md](../../data-models/portfolio-simulation.md). A change to any weight,
gate, threshold or rule creates `growth@v2`; `v1` is never edited. Do not tune on whether
known winners were caught.

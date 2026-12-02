# Local financial analysis and valuation

Research date: 2026-10-11. Prices: completed 2026-10-09 daily Alpaca **IEX raw** bars,
not consolidated SIP closing-auction prices. USD unless noted. No forward P/E estimates.

## Inputs and reproducibility

- Local bulk basics: 109,835 rows, 2,609 companies, filings through 2026-10-09; file
  modified 2026-10-10. No extraction or download was restarted for this analysis.
- Saved bulk features still dated September 13. Instead, established `add_all_features`
  and sector enrichment were applied to the candidate histories in research-only outputs.
- The notebook's attempted extraction failed at publication because its `.tmp` file was
  missing. A newer readable canonical basics file and successful summary exist, but the
  failed notebook alone does not certify their publication history. Exact cause unresolved.
- Eleven candidates have normalized histories. DE and AUR do not; absence reflects parser
  coverage, not an absence of SEC disclosures. Their EPS is read from local Company Facts.
- [Research calculation](../../../temp/analyze_robotic_automation.py),
  [EPS accession bridge](../../../temp/robotic_automation/eps_bridges.csv),
  [financial comparison](../../../temp/robotic_automation/comparison.csv) and
  [risk metrics](../../../temp/robotic_automation/risk_metrics.csv).

Run `conda run -n stock-analysis python temp/analyze_robotic_automation.py` against the
same local inputs/prices. Outputs are research artifacts under `temp/`; canonical data
and frozen backtest inputs remain unchanged. Credentials were loaded from the local
environment file without logging them; prices are stored separately with source/basis.

P/E denominator: annual GAAP diluted EPS + current fiscal YTD EPS - comparable prior-year
YTD EPS, using latest locally available facts filed by October 9. Units are explicitly
USD/share, forms 10-K/Q and amendments, with accession provenance retained. This bridge is
an approximation to four standalone quarterly EPS values because weighted-average diluted
shares differ between periods; rounded cents particularly distort tiny earnings. Comparable
period matching allows fiscal calendars and 52/53-week years. Historical split adjustments
and unusual EPS classifications require filing review before trading on these numbers.

Intuitive independently checks: 7.87 + 4.57 - 3.72 = 8.72; 423.915 / 8.72 = 48.61x.
SYM uses reported Class A diluted EPS, **not** consolidated NI times an arbitrary share count.
Negative EPS receives no P/E. No missing financial value is replaced by zero.

## Comparative snapshot

TTM revenue/CFO/FCF in billions. Growth is YoY TTM revenue; OM is TTM operating margin.
FCF is normalized CFO minus PPE capex, not necessarily management's FCF definition.

| Stock | Price | TTM EPS bridge | P/E bridge | Revenue | Growth | OM | CFO | FCF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ISRG | 423.915 | 8.72 | 48.6x | 11.03 | 20.7% | 31.3% | 3.71 | 3.22 |
| CGNX | 62.950 | 1.04 | 60.5x | 1.09 | 17.1% | 21.9% | 0.28 | 0.27 |
| AMZN | 262.420 | 12.43 | 21.1x | 775.68 | 15.8% | 12.1% | 161.40 | -11.63 |
| CAT | 800.630 | 23.22 | 34.5x | 74.73 | 18.4% | 17.5% | 13.57 | 10.70 |
| SYM | 42.620 | 0.04 | ~1,066x* | 2.65 | 24.1% | 0.9% | 0.84* | unknown |
| TER | 402.750 | 7.28 | 55.3x | 4.46 | 57.9% | 30.2% | 1.06 | 0.80 |
| NVDA | 229.350 | 7.91 | 29.0x* | 302.97 | 83.4% | 65.2% | 134.36 | 127.01 |
| GOOGL | 351.630 | 19.93 | 17.6x* | 445.87 | 20.1% | 33.1% | 185.68 | 53.27 |
| ROK | 432.540 | 10.68 | 40.5x | 8.97 | unknown | 22.7% | 1.73 | unknown |
| UBER | 71.510 | 4.56 | 15.7x* | 55.23 | 16.7% | 12.1% | 10.42 | 10.12 |
| TSLA | 382.680 | 1.08 | 354.3x | 103.62 | 11.8% | 4.2% | 18.69 | 5.76 |
| DE | 620.855 | 17.99 | 34.5x | unknown | unknown | unknown | unknown | unknown |
| AUR | 5.850 | -0.46 | not meaningful | unknown | unknown | unknown | unknown | unknown |

Most financial periods end June 2026; CGNX July 5, TER June 28, SYM June 27, NVDA July 26,
and DE EPS August 2. These are latest reported accounts, not October operating results.
Prices are precise provider observations, not a claim that identical execution was available.

## Quality versus forensic risk

**ISRG:** best verified financial quality in the directly exposed group: 29.2% normalized
FCF margin, current ratio 4.96 and local share count down 1.3% YoY. Procedure expansion and
instrument/service mix support cash generation. Q2 tariff refund added $0.08 EPS and SBC tax
benefit $0.05; GAAP earnings should not be confused with entirely recurring earnings. Premium
valuation leaves room for multiple compression even if deployments grow.

**CGNX:** 24.6% FCF margin and current ratio 3.93 support resilience; local shares increased
0.2%. Its 60.5x bridge is higher than ISRG despite lower growth: automation exposure alone
does not establish attractive value. Cyclicality and customer concentration need review.

**AMZN:** strong CFO does not currently cover normalized capex; FCF margin is -1.5%. The
robotics thesis concerns productivity inside a diversified, capital-intensive company.
TTM NI materially exceeds operating income: reconcile investment/tax/nonoperating effects
before interpreting 21.1x as a recurring-earnings valuation.

**SYM:** prioritize reconciliation. Local Sloan accruals magnitude is 26.5% of assets;
Altman and inventory divergence also flag. High deferred revenue can distort conventional
distress scores, but does not justify dismissing the underlying cash/obligation analysis.
Q3 release reports negative CFO of $147.3m and company FCF of -$164.6m despite positive
nine-month CFO of $305.6m. Prior nine-month CFO was revised down $58.2m via an acquisition
cash-flow reclassification. The local $836.3m TTM CFO therefore needs period-by-period
reconciliation; do not use it to infer normalized cash profitability. Normalized capex/FCF
are missing, and company FCF also deducts capitalized software.

Q3 consolidated NI was $55m, but $43.3m belonged to noncontrolling interests; common-holder
NI was $11.7m, EPS $0.09. The Class A annual/YTD bridge gives approximately $0.04 TTM EPS:
the mechanically huge multiple is sensitive to rounding and not a useful investment anchor.
Unbilled receivables grew from $181.7m to $459.8m since September 2025. SBC and $424.3m
net Class A issuance also matter. Reconcile ownership, cash flows and customer funding first.

**NVDA:** local Sloan +24.7%, CFO/NI divergence, Beneish and inventory divergence flag;
inventory growth exceeds revenue growth by 27.7 percentage points. NI of $192.9bn exceeds
CFO $134.4bn and operating income about $197.6bn. The score is a screening signal, not
proof of misconduct. Validate periods, taxonomy mappings, investments/taxes and working
capital before ranking 29.0x as inexpensive or treating the group as forensic-clear.

**GOOGL:** local NI $244.2bn exceeds both operating income about $147.6bn and CFO $185.7bn.
The 17.6x GAAP bridge needs nonoperating/tax reconciliation; it is not a Waymo multiple.

**Other candidates:** CAT combines equipment and financing economics; TER's semiconductor
cycle obscures robotics segment economics. ROK lacks TTM growth and FCF, preventing a full
comparison. UBER's Altman flag needs working-capital/business-model interpretation, with
current ratio 0.84 and nonoperating earnings review. TSLA has a Sloan flag and apparent
22.5% share growth: verify share-class/date consistency rather than assuming actual dilution
of that amount. Its earnings multiple still requires substantial future optionality.

Missing Beneish inputs produce false flags for many candidates, not forensic clearance.
Missing long-term debt does not mean debt-free. Piotroski scores also penalize unavailable
inputs rather than certify completeness. No candidate gets a clean integrity verdict here.

## Limits and next decisions

The extraction uses consolidated company data with representative revenue-filing provenance;
different facts can come from different restatements. This is a latest-snapshot comparison,
not point-in-time backtest evidence. Currency is not normalized in basics; the USD-listed US
issuer group and EPS units were selected deliberately, but all underlying monetary concepts
remain subject to source reconciliation. Group margins are not robotics segment margins.

Before investment sizing: reconcile SYM/NVDA flagged inputs, separate nonrecurring earnings,
validate split-adjusted EPS and current share classes, obtain missing DE/AUR normalized
accounts, and build segment-level downside/base/upside cases. Existing automated flags are
review gates; missing data and superficially low P/E are not reasons to bypass them.

## Disclosure checks

- [Intuitive Q2 2026 earnings](https://investor.intuitivesurgical.com/news-releases/news-release-details/intuitive-announces-second-quarter-earnings-6).
- [Symbotic Q3 FY2026 earnings and cash-flow revision](https://ir.symbotic.com/news-releases/news-release-details/symbotic-reports-third-quarter-fiscal-year-2026-results).
- [Symbotic referenced 10-Q](https://ir.symbotic.com/sec-filings/sec-filing/10-q/0001837240-26-000043).

Assertions checked against persisted outputs: all 13 candidates retained; Intuitive bridge
equals $8.72; price/EPS equals 48.6141x; Aurora P/E remains null. Editor diagnostics found
no errors in the research script. These checks do not certify every extracted financial fact.
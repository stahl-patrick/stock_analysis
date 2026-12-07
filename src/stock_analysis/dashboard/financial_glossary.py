"""Beginner-friendly explanations for every line and ratio on the financial-statement learning page.

Keys are `basics` column names for reported lines and the derived-line/ratio keys emitted by
`build_financial_statements()`. `xbrl_concepts` lists the concept names the bulk extractor tries
for a `basics` column, in priority order (EdgarTools `get_synonym_groups()`, plus the project's
own `goodwill_impairment` group); derived lines have none and describe their formula in `source`.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GlossaryEntry:
    label: str
    statement: str
    definition: str
    why_it_matters: str
    source: str
    caveats: str
    xbrl_concepts: tuple[str, ...] = ()
    how_to_read: str = ""


TAG_SELECTION_NOTE = (
    "Reported values come from the SEC Company Facts (XBRL) data. The extractor looks for each "
    "listed concept name; when several filings or concepts report the same period, the most "
    "recently filed value wins (ties go to the earlier concept in the list). Values can therefore "
    "reflect later restatements rather than the number originally filed."
)
FLOW_NOTE = (
    "Flow item (measured over a period). Stored as a discrete quarter: a fiscal Q4 is derived as "
    "the 10-K full-year amount minus the three 10-Q quarters, and year-to-date 10-Q amounts are "
    "differenced into single quarters. Annual figures on this page are the sum of the four "
    "discrete quarters and are only shown when all four are available."
)
INSTANT_NOTE = (
    "Point-in-time item (a balance at the period-end date). Annual figures use the fiscal "
    "year-end (Q4) balance; nothing is summed."
)
PROVENANCE_NOTE = (
    "The form and filing date shown belong to the filing that first made the period available "
    "(once revenue, net income, operating income and operating cash flow were all reported). "
    "The values are the latest reported ones, so a later filing (e.g. next year's 10-K "
    "comparative column) may have restated them. Quarters filed before the company tagged XBRL "
    "data or went public show the date of the first later report that included them."
)


def _concepts_source(concepts: tuple[str, ...]) -> str:
    return "XBRL concepts tried, in priority order: " + ", ".join(concepts) + "."


def _reported(
    label: str,
    statement: str,
    definition: str,
    why_it_matters: str,
    concepts: tuple[str, ...],
    caveats: str,
) -> GlossaryEntry:
    return GlossaryEntry(
        label=label,
        statement=statement,
        definition=definition,
        why_it_matters=why_it_matters,
        source=_concepts_source(concepts),
        caveats=caveats,
        xbrl_concepts=concepts,
    )


_INCOME = "Income statement"
_BALANCE = "Balance sheet"
_CASH = "Cash-flow statement"
_RATIO = "Key ratios"
_OPTIONAL = "Best-effort item: not every company tags it, so it is often missing (shown as —, never as 0)."
_DERIVED = "Calculated on this page, not reported by the company; it is missing whenever any input is missing."

GLOSSARY: dict[str, GlossaryEntry] = {
    # Income statement
    "revenue": _reported(
        "Revenue",
        _INCOME,
        "Money earned from selling the company's products and services during the period "
        "(the 'top line'), before any costs are subtracted.",
        "The starting point for almost every analysis: growth in revenue shows whether demand for "
        "the business is expanding, and margins are measured as a share of revenue.",
        (
            "Revenues",
            "RegulatedAndUnregulatedOperatingRevenue",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "Revenue",
            "SalesRevenueNet",
            "SalesRevenueGoodsNet",
            "TotalRevenues",
            "NetSales",
            "OperatingRevenue",
            "RevenuesNetOfInterestExpense",
            "RevenueFromContractsWithCustomers",
        ),
        FLOW_NOTE + " The total (Revenues) is preferred over contract revenue, which can exclude "
        "lease, interest or other revenue, or be gross of rebates (e.g. Mastercard). For banks and "
        "insurers 'revenue' tagging varies widely, so compare with care.",
    ),
    "cost_of_revenue": _reported(
        "Cost of revenue",
        _INCOME,
        "The direct cost of producing what was sold: materials, manufacturing, and the cost of "
        "delivering services (also called cost of goods sold or cost of sales).",
        "Revenue minus this cost is gross profit. A rising cost share can signal pricing pressure "
        "or higher input costs.",
        (
            "CostOfRevenue",
            "CostOfGoodsAndServicesSold",
            "CostOfGoodsSold",
            "CostOfSales",
            "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
            "DirectOperatingCosts",
        ),
        FLOW_NOTE + " " + _OPTIONAL + " Many service companies and most banks report no cost of "
        "revenue; some tags exclude depreciation.",
    ),
    "gross_profit": GlossaryEntry(
        "Gross profit",
        _INCOME,
        "What is left from revenue after paying the direct cost of what was sold.",
        "Shows how much each sale contributes towards paying for research, marketing, overheads "
        "and profit. Compare it with revenue via the gross margin.",
        "Revenue − Cost of revenue.",
        _DERIVED + " It is missing when cost of revenue is not tagged.",
    ),
    "operating_expenses": GlossaryEntry(
        "Operating expenses (implied)",
        _INCOME,
        "Costs of running the business that are not directly tied to producing what was sold, such "
        "as research and development, sales and marketing, and general administration.",
        "Shows how much the company spends to run and grow the business; a growing share of "
        "revenue eats into operating profit.",
        "Revenue − Cost of revenue − Operating income (the remainder between gross profit and "
        "operating income).",
        _DERIVED + " Because it is a remainder, it also absorbs anything else the company "
        "classifies between gross profit and operating income (e.g. impairments, restructuring).",
    ),
    "sga_expense": _reported(
        "Selling, general & administrative (SG&A)",
        _INCOME,
        "Costs of selling the products (sales staff, marketing) and running the company (management, "
        "offices, legal, finance). Shown as part of operating expenses.",
        "Analysts watch SG&A relative to revenue to judge cost discipline and operating leverage.",
        (
            "SellingGeneralAndAdministrativeExpense",
            "GeneralAndAdministrativeExpense",
            "AdministrativeExpense",
        ),
        FLOW_NOTE + " " + _OPTIONAL + " If the company has no combined SG&A tag, a narrower "
        "concept (e.g. only general and administrative) may be used instead (e.g. Microsoft has "
        "no combined SG&A concept).",
    ),
    "goodwill_impairment": _reported(
        "Goodwill impairment",
        _INCOME,
        "A write-down recorded when an acquired business is judged to be worth less than the "
        "goodwill carried for it on the balance sheet.",
        "A non-cash charge, but a signal that a past acquisition did not deliver the value paid "
        "for it.",
        ("GoodwillImpairmentLoss", "GoodwillAndIntangibleAssetImpairment"),
        FLOW_NOTE + " " + _OPTIONAL + " Most periods have no impairment and nothing is tagged, "
        "so missing usually (but not certainly) means none was recorded. The second concept "
        "also includes intangible-asset impairments.",
    ),
    "operating_income": _reported(
        "Operating income",
        _INCOME,
        "Profit from the core business after cost of revenue and operating expenses, before "
        "interest, other non-operating items and income taxes.",
        "Shows how profitable the business itself is, independent of how it is financed or "
        "taxed. Divide by revenue for the operating margin.",
        (
            "OperatingIncomeLoss",
            "OperatingIncome",
            "IncomeLossFromContinuingOperationsBeforeInterestAndTaxes",
            "ProfitLossFromOperatingActivities",
        ),
        FLOW_NOTE + " Negative values are operating losses.",
    ),
    "non_operating_and_taxes": GlossaryEntry(
        "Other income/expense and taxes, net (implied)",
        _INCOME,
        "Everything between operating income and net income: interest earned or paid, investment "
        "gains or losses, other non-operating items, and income taxes.",
        "Usually negative because income tax is a cost. Large swings point to one-off gains or "
        "losses, heavy debt interest, or unusual tax effects worth reading about in the filing.",
        "Net income − Operating income.",
        _DERIVED + " It can also include discontinued operations or minority (noncontrolling) "
        "interests depending on which net-income concept was tagged.",
    ),
    "net_income": _reported(
        "Net income",
        _INCOME,
        "The 'bottom line': profit (or loss) for the period after all costs, interest and taxes.",
        "The basis for earnings per share and the price/earnings ratio. Compare it with operating "
        "cash flow: profits that never turn into cash deserve scrutiny.",
        (
            "NetIncomeLoss",
            "ProfitLossAttributableToOwnersOfParent",
            "ProfitLoss",
            "NetIncome",
            "NetEarnings",
            "NetIncomeLossAttributableToParent",
            "IncomeLossFromContinuingOperations",
        ),
        FLOW_NOTE + " ProfitLoss includes the share of noncontrolling interests, and "
        "IncomeLossFromContinuingOperations excludes discontinued operations, so the meaning can "
        "differ slightly by company.",
    ),
    # Balance sheet
    "total_current_assets": _reported(
        "Total current assets",
        _BALANCE,
        "Cash and other assets expected to be turned into cash or used up within a year "
        "(e.g. receivables, inventory, short-term investments).",
        "Compared with current liabilities to judge whether the company can pay its near-term bills.",
        ("AssetsCurrent",),
        INSTANT_NOTE + " " + _OPTIONAL + " Banks and insurers usually do not present a "
        "current/non-current split.",
    ),
    "accounts_receivable": _reported(
        "Accounts receivable",
        _BALANCE,
        "Money customers owe the company for goods or services already delivered.",
        "Receivables growing much faster than revenue can mean looser credit terms or "
        "aggressive revenue recognition (see days sales outstanding).",
        (
            "AccountsReceivableNetCurrent",
            "AccountsReceivableNet",
            "ReceivablesNetCurrent",
            "AccountsReceivableGross",
        ),
        INSTANT_NOTE + " " + _OPTIONAL + " Usually net of an allowance for doubtful accounts; "
        "the gross concept is a last resort. ReceivablesNetCurrent can include non-trade receivables.",
    ),
    "inventory": _reported(
        "Inventory",
        _BALANCE,
        "Goods held for sale and the materials and work in progress used to make them.",
        "Inventory piling up faster than sales can foreshadow discounts or write-downs.",
        ("InventoryNet", "InventoryGross", "InventoryFinishedGoods"),
        INSTANT_NOTE + " " + _OPTIONAL + " Software and service companies often hold none. "
        "InventoryFinishedGoods covers only finished goods.",
    ),
    "non_current_assets": GlossaryEntry(
        "Non-current assets (implied)",
        _BALANCE,
        "Assets expected to benefit the company for more than a year: property and equipment, "
        "long-term investments, goodwill and other intangibles.",
        "Shows how capital-intensive the business is and how much of it was bought through "
        "acquisitions (goodwill).",
        "Total assets − Total current assets.",
        _DERIVED,
    ),
    "property_plant_equipment": _reported(
        "Property, plant & equipment",
        _BALANCE,
        "Physical assets used to run the business, such as buildings, machines, data centers and "
        "stores, usually after subtracting accumulated depreciation (net).",
        "Large and growing PP&E means the business needs heavy ongoing investment (capex) to grow.",
        ("PropertyPlantAndEquipmentNet", "FixedAssets"),
        INSTANT_NOTE + " " + _OPTIONAL + " Gross PP&E (before depreciation) is not used, so the "
        "value is missing when the company tags only the gross amount.",
    ),
    "goodwill": _reported(
        "Goodwill",
        _BALANCE,
        "The part of an acquisition's price above the fair value of the identifiable assets "
        "bought; it represents things like brand, customers and expected synergies.",
        "A large goodwill share of total assets means growth came from acquisitions and carries "
        "the risk of future impairments.",
        ("Goodwill",),
        INSTANT_NOTE + " " + _OPTIONAL + " Companies that never made a sizeable acquisition "
        "have none and usually tag nothing.",
    ),
    "total_assets": _reported(
        "Total assets",
        _BALANCE,
        "Everything the company owns or controls that has economic value, at the balance-sheet date.",
        "The size of the business's resources; the denominator for return on assets and the "
        "left side of the accounting equation Assets = Liabilities + Equity.",
        ("Assets", "AssetsTotal"),
        INSTANT_NOTE,
    ),
    "total_current_liabilities": _reported(
        "Total current liabilities",
        _BALANCE,
        "Obligations due within a year, such as supplier bills, short-term debt, accrued "
        "expenses and customer prepayments.",
        "Compared with current assets (current ratio) to judge short-term liquidity.",
        ("LiabilitiesCurrent",),
        INSTANT_NOTE + " " + _OPTIONAL + " Banks and insurers usually do not present a "
        "current/non-current split.",
    ),
    "non_current_liabilities": GlossaryEntry(
        "Non-current liabilities (implied)",
        _BALANCE,
        "Obligations due after more than a year, such as long-term debt, lease liabilities, "
        "pensions and deferred taxes.",
        "Shows long-term commitments the company must fund from future cash flows.",
        "Total liabilities − Total current liabilities.",
        _DERIVED,
    ),
    "long_term_debt": _reported(
        "Long-term debt",
        _BALANCE,
        "Borrowings (bonds, loans, notes) that are repayable after more than a year.",
        "More debt raises interest costs and financial risk, but can also boost returns to "
        "shareholders; compare it with equity and cash flow.",
        (
            "LongTermDebtNoncurrent",
            "LongTermDebt",
            "LongTermDebtAndCapitalLeaseObligations",
            "LongTermBorrowings",
            "LongTermNotesAndLoans",
        ),
        INSTANT_NOTE + " " + _OPTIONAL + " LongTermDebt can include the current portion due "
        "within a year, and some concepts include finance-lease obligations, so it may not "
        "match the as-filed non-current line exactly.",
    ),
    "total_liabilities": _reported(
        "Total liabilities",
        _BALANCE,
        "Everything the company owes to others: suppliers, lenders, employees, tax authorities "
        "and customers who prepaid.",
        "Compared with equity to judge leverage, i.e. how much of the business is financed by "
        "other people's money.",
        ("Liabilities", "LiabilitiesTotal"),
        INSTANT_NOTE + " Some companies (e.g. Amazon) do not tag a total; then the extractor uses "
        "the accounting equation Total assets − Stockholders' equity, so the balance-sheet check "
        "balances by construction for that period.",
    ),
    "retained_earnings": _reported(
        "Retained earnings (accumulated deficit)",
        _BALANCE,
        "All profits the company has earned since it started, minus all losses and dividends paid out.",
        "Positive and rising retained earnings show a history of profitability; a deficit is "
        "common for young or loss-making companies, and large buybacks can also reduce it.",
        ("RetainedEarningsAccumulatedDeficit", "RetainedEarnings"),
        INSTANT_NOTE + " " + _OPTIONAL,
    ),
    "stockholders_equity": _reported(
        "Stockholders' equity",
        _BALANCE,
        "The owners' stake: what would be left for shareholders if all assets were sold at their "
        "book values and all liabilities paid (Assets − Liabilities).",
        "The book value of the company; the denominator for return on equity and price-to-book.",
        (
            "StockholdersEquity",
            "StockholdersEquityAttributableToParent",
            "EquityAttributableToParent",
            "ShareholdersEquity",
            "TotalEquity",
            "PartnersCapital",
            "MembersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
            "EquityAttributableToOwnersOfParent",
            "Equity",
        ),
        INSTANT_NOTE + " StockholdersEquity usually excludes noncontrolling (minority) interests, "
        "which then appear as a gap in the balance-sheet check. Equity can be negative after "
        "large losses or buybacks.",
    ),
    "liabilities_and_equity": GlossaryEntry(
        "Total liabilities and equity",
        _BALANCE,
        "The right-hand side of the accounting equation: how the company's assets are financed.",
        "It should equal total assets. A gap here usually means an item outside the two totals "
        "(e.g. noncontrolling interest or temporary/mezzanine equity) or a tagging difference.",
        "Total liabilities + Stockholders' equity.",
        _DERIVED,
    ),
    "common_shares_outstanding": _reported(
        "Common shares outstanding",
        _BALANCE,
        "The number of the company's common shares held by investors at the period end (a count, not dollars).",
        "Dividing profits or book value by shares gives per-share figures; a rising count means "
        "dilution, a falling count means buybacks.",
        ("CommonStockSharesOutstanding", "NumberOfSharesOutstanding"),
        INSTANT_NOTE + " " + _OPTIONAL + " Not adjusted for stock splits.",
    ),
    # Cash-flow statement
    "depreciation_and_amortization": _reported(
        "Depreciation & amortization",
        _CASH,
        "The non-cash expense that spreads the cost of equipment, buildings and acquired "
        "intangibles over their useful lives.",
        "It reduces net income without using cash in the period, so it is added back when "
        "moving from net income to operating cash flow.",
        (
            "DepreciationAndAmortization",
            "DepreciationDepletionAndAmortization",
            "Depreciation",
            "AmortizationOfIntangibleAssets",
        ),
        FLOW_NOTE + " " + _OPTIONAL + " Depreciation or AmortizationOfIntangibleAssets alone "
        "cover only part of the total.",
    ),
    "other_operating_cash_items": GlossaryEntry(
        "Working capital and other adjustments (implied)",
        _CASH,
        "Other differences between profit and operating cash: changes in receivables, inventory "
        "and payables, stock-based compensation, deferred taxes and similar items.",
        "Large negative values mean profits are tied up in working capital; persistent gaps "
        "between net income and cash flow deserve a closer look.",
        "Operating cash flow − Net income − Depreciation & amortization.",
        _DERIVED + " It is missing when depreciation & amortization is not tagged.",
    ),
    "operating_cash_flow": _reported(
        "Operating cash flow",
        _CASH,
        "Cash generated (or used) by the company's day-to-day business during the period.",
        "Harder to flatter with accounting choices than net income; healthy companies usually "
        "generate operating cash flow at or above net income over time.",
        (
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        ),
        FLOW_NOTE,
    ),
    "capex": _reported(
        "Capital expenditures",
        _CASH,
        "Cash spent buying or building long-lived assets such as equipment, buildings and data centers.",
        "Money that must be reinvested to maintain and grow the business; subtracted from "
        "operating cash flow to get free cash flow.",
        (
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "CapitalExpenditures",
            "PurchaseOfPropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
        ),
        FLOW_NOTE + " " + _OPTIONAL + " The tags record the payment as a positive number; this "
        "page shows it negative, as a cash outflow, like the filed cash-flow statement. A few "
        "filers tag a negative value, which then appears here as positive.",
    ),
    "free_cash_flow": GlossaryEntry(
        "Free cash flow",
        _CASH,
        "Cash from operations left over after paying for capital expenditures.",
        "Cash available for dividends, buybacks, debt repayment or acquisitions; many investors "
        "value companies on free cash flow rather than earnings.",
        "Operating cash flow − Capital expenditures (the capex line is shown as a negative outflow, "
        "so the two lines add up).",
        _DERIVED + " It is missing when capex is not tagged. This simple definition ignores "
        "acquisitions and lease payments.",
    ),
    # Key ratios
    "gross_margin": GlossaryEntry(
        "Gross margin",
        _RATIO,
        "Gross profit as a percentage of revenue.",
        "How many cents of every sales dollar remain after direct costs; high, stable gross "
        "margins often indicate pricing power.",
        "Gross profit ÷ Revenue.",
        _DERIVED + " Not meaningful for banks and insurers, which rarely report cost of revenue.",
        how_to_read="Higher is better; compare with the company's own history and with direct competitors.",
    ),
    "operating_margin": GlossaryEntry(
        "Operating margin",
        _RATIO,
        "Operating income as a percentage of revenue.",
        "How profitable the core business is after all operating costs; compare with peers in "
        "the same industry.",
        "Operating income ÷ Revenue.",
        _DERIVED,
        how_to_read="Higher is better; a rising margin while revenue grows shows operating leverage.",
    ),
    "net_margin": GlossaryEntry(
        "Net margin",
        _RATIO,
        "Net income as a percentage of revenue.",
        "The share of revenue that ends up as profit for shareholders after everything, "
        "including interest and taxes.",
        "Net income ÷ Revenue.",
        _DERIVED + " One-off gains, losses or tax effects can move it sharply in a single period.",
        how_to_read="Higher is better, but check one-off items when it jumps or diverges from the operating margin.",
    ),
    "fcf_margin": GlossaryEntry(
        "Free-cash-flow margin",
        _RATIO,
        "Free cash flow as a percentage of revenue.",
        "How much of each sales dollar becomes spare cash; compare with net margin to see whether "
        "profits turn into cash.",
        "Free cash flow ÷ Revenue.",
        _DERIVED + " Single quarters are noisy because of timing of payments; annual views are steadier.",
        how_to_read="Positive and close to (or above) the net margin means profits are backed by cash.",
    ),
    "current_ratio": GlossaryEntry(
        "Current ratio",
        _RATIO,
        "Current assets divided by current liabilities.",
        "Above 1 means short-term assets cover short-term obligations; well below 1 can signal "
        "liquidity strain, though some strong companies run low ratios deliberately.",
        "Total current assets ÷ Total current liabilities.",
        _DERIVED + " Not meaningful for banks and insurers, which usually do not split current items.",
        how_to_read="Around 1 or more is usually comfortable; judge it against the industry norm.",
    ),
    "liabilities_to_equity": GlossaryEntry(
        "Liabilities to equity",
        _RATIO,
        "Total liabilities divided by stockholders' equity.",
        "A leverage measure: higher means more of the business is financed by creditors rather "
        "than owners. Banks naturally run very high values.",
        "Total liabilities ÷ Stockholders' equity.",
        _DERIVED + " Negative when equity is negative (e.g. after large buybacks), which makes "
        "the ratio hard to interpret.",
        how_to_read="Lower means less reliance on creditors; compare within the same industry.",
    ),
    "balance_sheet_identity": GlossaryEntry(
        "Balance-sheet check",
        _BALANCE,
        "The accounting equation: Total assets = Total liabilities + Stockholders' equity.",
        "Every balance sheet must balance; checking it is a quick test that the extracted totals "
        "fit together.",
        "Total assets − (Total liabilities + Stockholders' equity).",
        "An exact match can also come from the extractor's fallback that computes liabilities as "
        "assets minus equity. Gaps typically come from noncontrolling interests or "
        "temporary/mezzanine equity that sit outside the tagged equity total.",
    ),
}

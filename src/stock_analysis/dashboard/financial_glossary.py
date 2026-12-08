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
    icon: str = ""
    tagline: str = ""
    whats_inside: tuple[str, ...] = ()
    kind_badge: str = ""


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
    *,
    icon: str,
    tagline: str,
    whats_inside: tuple[str, ...],
    kind_badge: str,
) -> GlossaryEntry:
    return GlossaryEntry(
        label=label,
        statement=statement,
        definition=definition,
        why_it_matters=why_it_matters,
        source=_concepts_source(concepts),
        caveats=caveats,
        xbrl_concepts=concepts,
        icon=icon,
        tagline=tagline,
        whats_inside=whats_inside,
        kind_badge=kind_badge,
    )


_INCOME = "Income statement"
_BALANCE = "Balance sheet"
_CASH = "Cash-flow statement"
_RATIO = "Key ratios"
_FLOW_BADGE = "⏱️ Over a period"
_INSTANT_BADGE = "📸 One-day snapshot"
_CALC_BADGE = "🧮 Calculated here"
_OPTIONAL = "Best-effort item: not every company tags it, so it is often missing (shown as —, never as 0)."
_DERIVED = "Calculated on this page, not reported by the company; it is missing whenever any input is missing."

GLOSSARY: dict[str, GlossaryEntry] = {
    # Income statement
    "revenue": _reported(
        "Revenue",
        _INCOME,
        "The total cash-register ring before paying for ingredients, rent, or the taxman. "
        "It sounds simple, but 'revenue' is one of the slipperiest words in finance — two "
        "companies can book the exact same dollar in completely different ways.",
        "It tells you whether customers actually want more of what the company sells. "
        "Everything else on this page is just what's left after people take their cut.",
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
        "Prefer the company's total revenue over narrow contract-revenue lines. Banks and "
        "insurers define revenue very differently, so avoid comparing them straight against retailers.",
        icon="💵",
        tagline="The cash-register ring (before anyone gets paid)",
        whats_inside=(
            "Grocery store: every banana scanned at checkout.",
            "Software / streaming: annual subscriptions dripped in month-by-month, even if paid upfront.",
            "Marketplaces & card networks: sometimes just their middleman cut, sometimes the full ticket before rebates.",
            "Banks & insurers: interest earned and premiums — a totally different animal.",
        ),
        kind_badge=_FLOW_BADGE,
    ),
    "cost_of_revenue": _reported(
        "Cost of revenue",
        _INCOME,
        "What it directly costs to make or deliver the thing you just sold — the coffee beans "
        "and cups, not the billboard outside or the CEO's chair.",
        "If this grows faster than revenue, either suppliers are squeezing the company or it's "
        "having to discount to move goods.",
        (
            "CostOfRevenue",
            "CostOfGoodsAndServicesSold",
            "CostOfGoodsSold",
            "CostOfSales",
            "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
            "DirectOperatingCosts",
        ),
        "Many service companies and most banks don't report this line at all (so it shows as —). "
        "Some companies leave factory depreciation out of this line and tuck it elsewhere.",
        icon="🏭",
        tagline="The ingredients & factory floor bill",
        whats_inside=(
            "Car maker: steel, batteries, factory workers, shipping.",
            "Cloud / software firm: server bills, hosting, customer support — tiny compared to factories.",
            "Banks & pure-service firms: often blank because there's no 'widget' being built.",
        ),
        kind_badge=_FLOW_BADGE,
    ),
    "gross_profit": GlossaryEntry(
        "Gross profit",
        _INCOME,
        "What's left in the till after paying for the ingredients — before rent, marketing, "
        "engineers, interest, or taxes show up with their hands out.",
        "Think of it as the fuel tank for running the rest of the business. High gross profit "
        "means each extra sale brings in lots of spare money to cover overhead.",
        "Revenue − Cost of revenue",
        "Blank whenever the company doesn't report a separate cost of revenue.",
        icon="🥧",
        tagline="What's left after paying for the ingredients",
        whats_inside=(
            "High (70%+): software, luxury brands — cheap to make one more copy, pricey to buy.",
            "Low (15–25%): supermarkets, airlines — thin slice on every dollar, relying on huge volume.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "operating_expenses": GlossaryEntry(
        "Operating expenses (implied)",
        _INCOME,
        "The cost of keeping the lights on and trying to grow — engineers, ads, offices, "
        "lawyers, and the snack pantry. Everything between gross profit and operating profit.",
        "Great businesses grow revenue much faster than these overhead bills. When overhead "
        "balloons without matching sales, profits vanish fast.",
        "Revenue − Cost of revenue − Operating income",
        "Because this is calculated as the gap between gross profit and operating income, it "
        "also sweeps in one-off items like layoffs, restructuring, or write-downs.",
        icon="🏢",
        tagline="Keeping the lights on & chasing growth",
        whats_inside=(
            "R&D (inventing the next product) and marketing (convincing you to buy it).",
            "Headquarters, management salaries, legal, and IT.",
            "Surprise guests: restructuring charges or asset write-downs often land in this bucket.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "sga_expense": _reported(
        "Selling, general & administrative (SG&A)",
        _INCOME,
        "The 'suits, ads, and offices' bill — salespeople, marketing campaigns, executives, "
        "HR, legal, and headquarters rent. It sits inside operating expenses.",
        "A good barometer for whether a company is run lean or has developed a fondness for "
        "marble lobbies and Super Bowl ads.",
        (
            "SellingGeneralAndAdministrativeExpense",
            "GeneralAndAdministrativeExpense",
            "AdministrativeExpense",
        ),
        "Not every company reports one combined SG&A line — e.g. Microsoft splits sales & "
        "marketing from general & admin, so only the narrower admin slice may show up here.",
        icon="💼",
        tagline="Salespeople, ads, executives & headquarters",
        whats_inside=(
            "Selling: sales commissions, ad campaigns, store staff.",
            "General & admin: finance, HR, legal, executive pay, office rent.",
            "Watch out: some companies report only 'G&A' here and put marketing somewhere else.",
        ),
        kind_badge=_FLOW_BADGE,
    ),
    "goodwill_impairment": _reported(
        "Goodwill impairment",
        _INCOME,
        "The accounting equivalent of saying, 'Okay, we overpaid for that company we bought.' "
        "No cash leaves the bank today — the cash already left years ago when they bought it.",
        "Usually blank in normal years. When a big number suddenly appears, a past acquisition "
        "just face-planted.",
        ("GoodwillImpairmentLoss", "GoodwillAndIntangibleAssetImpairment"),
        "Blank usually means no write-down happened, though some companies lump intangible-asset "
        "write-downs into the same line.",
        icon="😬",
        tagline="Admitting a past acquisition wasn't worth it",
        whats_inside=(
            "Non-cash hit: hurts reported profit today, doesn't touch today's bank account.",
            "Sometimes includes write-downs on patents, brands, or customer lists too.",
        ),
        kind_badge=_FLOW_BADGE,
    ),
    "operating_income": _reported(
        "Operating income",
        _INCOME,
        "Profit from the actual day job — after making the product and running the company, "
        "but before the bank collects interest or the government collects taxes.",
        "The cleanest look at whether the core business actually makes money, regardless of "
        "how much debt the company carries or what tax breaks it got this year.",
        (
            "OperatingIncomeLoss",
            "OperatingIncome",
            "IncomeLossFromContinuingOperationsBeforeInterestAndTaxes",
            "ProfitLossFromOperatingActivities",
        ),
        "A negative number means the core business lost money (an operating loss).",
        icon="⚙️",
        tagline="Profit from the actual day job",
        whats_inside=(
            "Includes: core sales minus direct costs and day-to-day overhead.",
            "Leaves out: loan interest, stock-portfolio gains/losses, and income taxes.",
            "Also known on Wall Street as EBIT (earnings before interest and taxes).",
        ),
        kind_badge=_FLOW_BADGE,
    ),
    "non_operating_and_taxes": GlossaryEntry(
        "Other income/expense and taxes, net (implied)",
        _INCOME,
        "The 'side quests and the taxman' bucket — everything that happens between running the "
        "business and the final bottom line.",
        "Usually negative because taxes are a cost. If this swings wildly from quarter to "
        "quarter, look for a one-off investment windfall, heavy debt interest, or a tax quirk.",
        "Net income − Operating income",
        "May also include discontinued business lines or minority owners' share of profit.",
        icon="🧾",
        tagline="Interest, side bets & the taxman",
        whats_inside=(
            "Interest paid on debt (minus interest earned on cash piles).",
            "Gains or losses on investments, foreign currency, or selling a subsidiary.",
            "Income taxes — usually the biggest negative bite in here.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "net_income": _reported(
        "Net income",
        _INCOME,
        "The famous 'bottom line' — what's left for shareholders after suppliers, employees, "
        "lenders, and the taxman have all been paid.",
        "It drives earnings per share (EPS) and the P/E ratio. Just remember: accounting rules "
        "can dress up net income, so always peek at Operating Cash Flow to see if real cash showed up.",
        (
            "NetIncomeLoss",
            "ProfitLossAttributableToOwnersOfParent",
            "ProfitLoss",
            "NetIncome",
            "NetEarnings",
            "NetIncomeLossAttributableToParent",
            "IncomeLossFromContinuingOperations",
        ),
        "Slightly different definitions across companies: some include minority partners' share "
        "or exclude businesses being shut down.",
        icon="🏁",
        tagline="The famous bottom line",
        whats_inside=(
            "Everything from the core business plus interest, one-offs, and taxes.",
            "Can be boosted or crushed by non-cash paper gains, write-downs, or tax credits.",
            "Positive net income ≠ cash in the bank — compare it with Operating Cash Flow.",
        ),
        kind_badge=_FLOW_BADGE,
    ),
    # Balance sheet
    "total_current_assets": _reported(
        "Total current assets",
        _BALANCE,
        "Stuff the company owns that is already cash — or should turn into cash within the next "
        "12 months. Think of it as the company's checking account plus anything easy to cash in.",
        "Compare this with current liabilities to see if the company can comfortably pay this "
        "year's bills without breaking a sweat.",
        ("AssetsCurrent",),
        "Banks and insurers usually skip the current/non-current split, so this is often blank for them.",
        icon="💰",
        tagline="Cash & stuff turning into cash within a year",
        whats_inside=(
            "Cash and short-term investments sitting in the bank.",
            "Unpaid customer invoices (accounts receivable) and goods on the shelf (inventory).",
            "Prepaid expenses like annual insurance or rent paid ahead of time.",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "accounts_receivable": _reported(
        "Accounts receivable",
        _BALANCE,
        "'The check is in the mail.' Money customers owe the company for stuff already delivered "
        "and billed, but not yet paid for.",
        "Normal when companies sell on 30–60 day invoices. Red flag if this pile grows way faster "
        "than sales — it can mean customers are struggling to pay or sales were pushed too hard.",
        (
            "AccountsReceivableNetCurrent",
            "AccountsReceivableNet",
            "ReceivablesNetCurrent",
            "AccountsReceivableGross",
        ),
        "Usually shown net of expected deadbeats (bad-debt allowance). Rarely includes non-customer IOUs.",
        icon="📬",
        tagline="\"The check is in the mail\" — unpaid customer bills",
        whats_inside=(
            "B2B companies (chips, machinery, enterprise software): often huge, because invoices take 30–90 days.",
            "Cash-upfront businesses (coffee shops, supermarkets): tiny, because you pay at the counter.",
            "Usually trims out a small estimate for customers who will never pay.",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "inventory": _reported(
        "Inventory",
        _BALANCE,
        "Stuff sitting in warehouses, factories, or store shelves waiting to be turned into a "
        "sale. Too little means empty shelves; too much means running a museum of last year's stock.",
        "When inventory piles up faster than revenue, big clearance discounts or write-offs "
        "often follow.",
        ("InventoryNet", "InventoryGross", "InventoryFinishedGoods"),
        "Software and pure-service companies have nothing on shelves, so blank is completely normal.",
        icon="📦",
        tagline="Goods waiting on shelves & in warehouses",
        whats_inside=(
            "Raw materials (flour, silicon wafers) and half-built work-in-progress.",
            "Finished goods ready to ship to customers.",
            "Blank for software, streaming, and consulting firms — you can't stack code in a warehouse.",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "non_current_assets": GlossaryEntry(
        "Non-current assets (implied)",
        _BALANCE,
        "The long-haul stuff the company plans to use for years, not sell next Tuesday — "
        "factories, data centers, patents, long-term investments, and goodwill.",
        "Shows how heavy the business is in physical gear or past acquisitions.",
        "Total assets − Total current assets",
        "Blank when current assets aren't broken out (common for banks).",
        icon="🏗️",
        tagline="Long-term gear, buildings & acquisitions",
        whats_inside=(
            "Physical assets: factories, stores, airplanes, server farms.",
            "Intangibles: goodwill from acquisitions, patents, trademarks.",
            "Long-term investments and leased spaces.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "property_plant_equipment": _reported(
        "Property, plant & equipment",
        _BALANCE,
        "The heavy physical stuff — buildings, factories, delivery trucks, retail stores, and "
        "data centers — valued at what they cost minus wear-and-tear (depreciation) so far.",
        "A giant, fast-growing number here means the company has to keep writing big checks for "
        "hardware just to stay competitive (think chipmakers, airlines, or AI cloud giants).",
        ("PropertyPlantAndEquipmentNet", "FixedAssets"),
        "Shown net of depreciation. Blank if the company only reports the original (gross) cost.",
        icon="🏢",
        tagline="Buildings, machines, stores & data centers",
        whats_inside=(
            "Heavy (railroads, utilities, cloud giants): huge physical footprint.",
            "Light (pure software, ad platforms): mostly laptops and office desks.",
            "Reflects original cost minus depreciation — NOT what the real estate would fetch today.",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "goodwill": _reported(
        "Goodwill",
        _BALANCE,
        "The extra amount paid when buying another company above the fair value of its actual "
        "stuff — basically the price tag on 'brand, loyal customers, and we promise there will be synergies.'",
        "A big chunk of assets in goodwill means the company grew by shopping rather than "
        "building. If those deals disappoint later, goodwill gets written down.",
        ("Goodwill",),
        "Companies that grew organically without major acquisitions simply have none (shown as —).",
        icon="🤝",
        tagline="The price tag on 'brand & synergies' from buyouts",
        whats_inside=(
            "Only created when one company buys another for more than its net asset value.",
            "Never fades away on a schedule — it sits here until an acquisition goes sour (impairment).",
            "A company's own homegrown brand (like Coca-Cola's) does NOT show up here.",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "total_assets": _reported(
        "Total assets",
        _BALANCE,
        "Everything the company owns or controls that has economic value on that single day — "
        "from cash in the vault to factories and patents.",
        "Measures the sheer size of the balance sheet. It's the left side of accounting's "
        "golden rule: Assets = Liabilities + Equity.",
        ("Assets", "AssetsTotal"),
        "Based on accounting (book) values, not what the company would sell for on the stock market.",
        icon="🏦",
        tagline="Everything the company owns on that day",
        whats_inside=(
            "Short-term stuff: cash, unpaid invoices, inventory.",
            "Long-term stuff: factories, data centers, patents, goodwill, investments.",
            "Careful: a bank's assets are mostly loans it made to customers — huge by design.",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "total_current_liabilities": _reported(
        "Total current liabilities",
        _BALANCE,
        "Bills and IOUs coming due within the next 12 months — supplier invoices, employee "
        "paychecks owed, short-term loans, and gift cards customers haven't redeemed yet.",
        "Put it next to current assets to check if the company has enough short-term cushion "
        "to pay everyone on time.",
        ("LiabilitiesCurrent",),
        "Banks and insurers usually don't separate short-term and long-term liabilities.",
        icon="📅",
        tagline="Bills & IOUs due within the next 12 months",
        whats_inside=(
            "Unpaid bills to suppliers (accounts payable) and taxes owed.",
            "Loans or bonds maturing this year.",
            "Customer prepayments / gift cards / annual subscriptions not yet earned (a 'good' liability!).",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "non_current_liabilities": GlossaryEntry(
        "Non-current liabilities (implied)",
        _BALANCE,
        "IOUs and promises that don't come due for more than a year — long-term bonds, "
        "multi-year store leases, employee pensions, and future tax bills.",
        "Shows the long-term tab the company will have to pay out of future cash flows.",
        "Total liabilities − Total current liabilities",
        "Blank when current liabilities aren't reported separately.",
        icon="🗓️",
        tagline="The long-term tab (due in over a year)",
        whats_inside=(
            "Long-term bonds and bank loans.",
            "Multi-year lease commitments (stores, planes, data centers).",
            "Deferred taxes and pension promises.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "long_term_debt": _reported(
        "Long-term debt",
        _BALANCE,
        "Borrowed money — bonds, bank loans, and notes — that the company doesn't have to pay "
        "back for more than a year.",
        "Debt is rocket fuel: it amplifies returns in good times and amplifies pain when sales "
        "dip or interest rates jump. Always compare it against cash flow.",
        (
            "LongTermDebtNoncurrent",
            "LongTermDebt",
            "LongTermDebtAndCapitalLeaseObligations",
            "LongTermBorrowings",
            "LongTermNotesAndLoans",
        ),
        "Depending on how a company tags it, this can occasionally include the slice due within "
        "a year or finance-lease obligations.",
        icon="💳",
        tagline="Bonds & loans due in over a year",
        whats_inside=(
            "Corporate bonds, term loans, and credit-line borrowings.",
            "Sometimes includes finance leases (e.g. leased aircraft or equipment).",
            "Usually excludes everyday supplier bills or customer deposits.",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "total_liabilities": _reported(
        "Total liabilities",
        _BALANCE,
        "Every dollar the company owes to outsiders — lenders, suppliers, landlords, employees, "
        "the taxman, and even customers who paid upfront.",
        "Shows how much of the company's assets were funded with other people's money instead "
        "of the owners' money.",
        ("Liabilities", "LiabilitiesTotal"),
        "A few companies (famously Amazon) don't tag a total liabilities line; in that case the "
        "extractor computes Total assets − Equity so the balance sheet still completes.",
        icon="📋",
        tagline="Everything the company owes to outsiders",
        whats_inside=(
            "Financial debt: bonds, bank loans, leases.",
            "Operating IOUs: supplier bills, owed wages, taxes.",
            "Not all liabilities are scary — prepaid subscriptions and customer deposits are in here too!",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "retained_earnings": _reported(
        "Retained earnings (accumulated deficit)",
        _BALANCE,
        "The company's lifetime piggy bank: every dollar of profit it has ever made since day "
        "one, minus every loss and every dividend handed back to shareholders.",
        "A big positive pile signals years of steady profits. A negative number ('accumulated "
        "deficit') means either a young/struggling company — or one that bought back tons of stock.",
        ("RetainedEarningsAccumulatedDeficit", "RetainedEarnings"),
        "Not actual cash sitting in a vault — it's an accounting scorecard of reinvested profits.",
        icon="🐷",
        tagline="The lifetime scoreboard of kept profits",
        whats_inside=(
            "Goes up when the company earns net income.",
            "Goes down when it loses money, pays dividends, or retires bought-back shares.",
            "A negative number doesn't always mean trouble — huge buybacks (like Home Depot or McDonald's) can push it negative.",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "stockholders_equity": _reported(
        "Stockholders' equity",
        _BALANCE,
        "The owners' leftover slice: if the company held a giant garage sale, sold every asset "
        "at its book value, and paid off every IOU, this is what would remain for shareholders.",
        "Also called 'book value.' Useful for banks and industrial firms, less so for asset-light "
        "tech companies whose real value is brand and software.",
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
        "Usually excludes minority partners' stakes in subsidiaries (which can create a small gap "
        "in the balance-sheet check). Can be negative after big losses or aggressive buybacks.",
        icon="🏠",
        tagline="The owners' stake (Assets minus IOUs)",
        whats_inside=(
            "Money originally invested by shareholders when buying stock from the company.",
            "Retained earnings (lifetime profits kept inside the business).",
            "Minus treasury stock (shares the company bought back from the market).",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    "liabilities_and_equity": GlossaryEntry(
        "Total liabilities and equity",
        _BALANCE,
        "How the company paid for everything it owns — part borrowed/owed (liabilities) and part "
        "owned by shareholders (equity).",
        "By the laws of accounting, this must match Total Assets. Any gap usually points to "
        "minority stakes sitting in between.",
        "Total liabilities + Stockholders' equity",
        "Blank if either total liabilities or equity is missing.",
        icon="⚖️",
        tagline="How the company funded all its assets",
        whats_inside=(
            "Total liabilities (other people's money) + Stockholders' equity (owners' money).",
            "Should equal Total Assets — check the balance-sheet test at the bottom of the page.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "common_shares_outstanding": _reported(
        "Common shares outstanding",
        _BALANCE,
        "How many slices the company's pizza is currently cut into (a count of shares, not dollars).",
        "Falling share count = buybacks (your slice of the pizza gets bigger). Rising share "
        "count = dilution (more slices, smaller piece for you).",
        ("CommonStockSharesOutstanding", "NumberOfSharesOutstanding"),
        "Raw share count as reported — not adjusted retroactively for stock splits.",
        icon="🍕",
        tagline="How many slices the pizza is cut into",
        whats_inside=(
            "All common shares held by public investors, founders, and insiders.",
            "Shrinks when the company buys back shares; grows when it issues stock or employee stock options.",
            "A sudden 4× or 10× jump usually means a stock split, not massive dilution!",
        ),
        kind_badge=_INSTANT_BADGE,
    ),
    # Cash-flow statement
    "depreciation_and_amortization": _reported(
        "Depreciation & amortization",
        _CASH,
        "An accountant's slow-motion receipt: spreading the cost of a factory, truck, or patent "
        "over the years it's used. No cash leaves the bank today — it's added back to profit here.",
        "Shows how fast the company's gear is wearing out on paper. Compare it with CapEx to see "
        "if the company is merely replacing old gear or genuinely expanding.",
        (
            "DepreciationAndAmortization",
            "DepreciationDepletionAndAmortization",
            "Depreciation",
            "AmortizationOfIntangibleAssets",
        ),
        "Sometimes a company only tags depreciation or only amortization, giving a partial total.",
        icon="⏳",
        tagline="Paper wear-and-tear (no cash leaves today)",
        whats_inside=(
            "Depreciation: physical stuff wearing out (machines, buildings, servers).",
            "Amortization: intangible stuff expiring (patents, acquired customer lists).",
            "Added back on the cash-flow statement because it lowered net income without spending cash.",
        ),
        kind_badge=_FLOW_BADGE,
    ),
    "other_operating_cash_items": GlossaryEntry(
        "Working capital and other adjustments (implied)",
        _CASH,
        "All the other reasons real cash didn't match paper profit — unpaid customer invoices, "
        "inventory piling up, supplier bills, and employee stock-based pay.",
        "If this is deeply negative year after year, paper profits are getting trapped in "
        "warehouses or unpaid invoices instead of reaching the bank.",
        "Operating cash flow − Net income − Depreciation & amortization",
        "Blank whenever depreciation & amortization isn't reported.",
        icon="🔄",
        tagline="The bridge from paper profit to real cash",
        whats_inside=(
            "Working capital swings: collecting invoices brings cash in; stocking up inventory takes cash out.",
            "Stock-based compensation: paying staff in shares hurts net income but saves cash today.",
            "Deferred taxes and other non-cash accounting adjustments.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "operating_cash_flow": _reported(
        "Operating cash flow",
        _CASH,
        "Real, spendable cash generated (or burned) by the everyday business. Profit is an "
        "opinion; cash in the bank is a fact.",
        "Much harder to dress up than net income. Healthy businesses usually bring in at least "
        "as much operating cash as net income over time.",
        (
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        ),
        "Single quarters can bounce around when big bills or tax payments happen to fall on "
        "one side of a quarter-end.",
        icon="🚰",
        tagline="Real cash pumped out by the day job",
        whats_inside=(
            "Starts with Net Income, adds back non-cash charges (like depreciation and stock pay).",
            "Adjusts for cash tied up in unpaid invoices, inventory, or supplier bills.",
            "Leaves out buying factories (CapEx), borrowing money, or paying dividends.",
        ),
        kind_badge=_FLOW_BADGE,
    ),
    "capex": _reported(
        "Capital expenditures",
        _CASH,
        "Cash spent buying or building big, long-lived stuff — factories, stores, delivery vans, "
        "and AI data centers. Shown negative here because cash is leaving the building.",
        "Some businesses barely need any; others have to pour billions into hardware every year "
        "just to stay in the race.",
        (
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "CapitalExpenditures",
            "PurchaseOfPropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
        ),
        "Displayed as a negative outflow like on the real statement. A few companies tag it with "
        "the opposite sign, which flips it positive here.",
        icon="🛠️",
        tagline="Cash spent on factories, stores & gear",
        whats_inside=(
            "Maintenance CapEx: replacing worn-out trucks, ovens, or servers just to stand still.",
            "Growth CapEx: building brand-new factories, stores, or data centers to expand.",
            "Does NOT include buying whole companies (acquisitions live on a separate line).",
        ),
        kind_badge=_FLOW_BADGE,
    ),
    "free_cash_flow": GlossaryEntry(
        "Free cash flow",
        _CASH,
        "The cash actually left in the company's wallet after running the business AND paying "
        "for the new equipment needed to keep going.",
        "This is the real prize for owners — the spare cash available for dividends, share "
        "buybacks, paying down debt, or building a rainy-day war chest.",
        "Operating cash flow − Capital expenditures",
        "Blank if CapEx isn't tagged. This classic shortcut ignores acquisitions and lease payments.",
        icon="💸",
        tagline="Spendable cash left in the wallet",
        whats_inside=(
            "Operating cash flow minus CapEx (since CapEx is shown negative, the two lines add up).",
            "What it funds: dividends, buybacks, debt payoff, or acquisitions.",
            "One caveat: heavy stock-based pay can make FCF look rosier than it really is.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    # Key ratios
    "gross_margin": GlossaryEntry(
        "Gross margin",
        _RATIO,
        "Out of every $1.00 of sales, how many cents are left after paying for the direct "
        "ingredients or delivery cost.",
        "A high, steady gross margin usually means customers love the product enough that the "
        "company doesn't have to fight on price.",
        "Gross profit ÷ Revenue",
        "Not meaningful for banks and insurers, which rarely report cost of revenue.",
        how_to_read="Higher is better — compare against direct rivals, not across totally different industries.",
        icon="🏷️",
        tagline="Cents kept per $1 of sales after direct costs",
        whats_inside=(
            "70%+: software, luxury goods, patented drugs.",
            "30–50%: consumer brands, industrial equipment.",
            "15–25%: grocery chains, wholesalers, airlines.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "operating_margin": GlossaryEntry(
        "Operating margin",
        _RATIO,
        "Out of every $1.00 of sales, how many cents survive as profit from the core business "
        "after paying both direct costs AND all day-to-day overhead.",
        "The best apples-to-apples profitability gauge when comparing two competitors with "
        "different debt loads or tax rates.",
        "Operating income ÷ Revenue",
        "Can be negative for young growth companies spending heavily on R&D or marketing.",
        how_to_read="Higher is better; rising margins alongside growing sales signal strong operating leverage.",
        icon="📈",
        tagline="Cents of core profit per $1 of sales",
        whats_inside=(
            "Captures both pricing power AND how disciplined management is with overhead.",
            "Ignores debt interest and tax surprises, making peer comparisons cleaner.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "net_margin": GlossaryEntry(
        "Net margin",
        _RATIO,
        "Out of every $1.00 of sales, how many cents actually make it all the way to the bottom "
        "line for shareholders after everything — including interest and taxes.",
        "Shows final profitability, though one-off investment gains or tax windfalls can make "
        "a single quarter look artificially heroic (or terrible).",
        "Net income ÷ Revenue",
        "Always check why it jumped if it moves far away from the operating margin.",
        how_to_read="Higher is better, but watch for one-off gains or tax quirks.",
        icon="🎯",
        tagline="Final cents of profit per $1 of sales",
        whats_inside=(
            "Includes everything: operations, debt interest, investment gains/losses, and taxes.",
            "If net margin is suddenly higher than operating margin, a one-off windfall probably happened.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "fcf_margin": GlossaryEntry(
        "Free-cash-flow margin",
        _RATIO,
        "Out of every $1.00 of sales, how many cents turn into real, spendable spare cash "
        "after paying for equipment and factories.",
        "The ultimate lie detector for earnings: if net margin is 20% every year but FCF margin "
        "is 2%, ask where all that 'profit' is actually going.",
        "Free cash flow ÷ Revenue",
        "Single quarters bounce around with bill-payment timing; annual views tell the truer story.",
        how_to_read="Positive and close to (or above) net margin means profits are backed by real cash.",
        icon="💎",
        tagline="Real spendable cash per $1 of sales",
        whats_inside=(
            "High FCF margin = cash-printing machine (often asset-light software or strong brands).",
            "Low or negative FCF margin = either struggling OR investing heavily in new factories/data centers.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "current_ratio": GlossaryEntry(
        "Current ratio",
        _RATIO,
        "How many dollars of short-term cash-ish stuff the company has for every $1.00 of bills "
        "coming due this year.",
        "A quick 'can they pay the rent?' check. Above 1.0 is generally comfy, though some "
        "cash-upfront businesses run below 1.0 on purpose.",
        "Total current assets ÷ Total current liabilities",
        "Not meaningful for banks and insurers, which don't split current vs. long-term items.",
        how_to_read="Around 1.0+ is usually comfortable; always compare with industry peers.",
        icon="🛟",
        tagline="Short-term cushion for this year's bills",
        whats_inside=(
            "1.5× – 2.5×: classic comfortable cushion for most businesses.",
            "Below 1.0×: could mean stress — OR a supermarket/Amazon that collects cash today and pays suppliers next month.",
            "Very high (5×+): super safe, or sitting on a mountain of idle cash.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "liabilities_to_equity": GlossaryEntry(
        "Liabilities to equity",
        _RATIO,
        "How many dollars the company owes to outsiders for every $1.00 of owners' equity. "
        "Basically: how much of this ship is funded by IOUs?",
        "Higher means more leverage — bigger gains in sunny weather, tighter squeeze in a storm. "
        "Banks naturally sit at 8×–12× because customer deposits count as liabilities.",
        "Total liabilities ÷ Stockholders' equity",
        "Turns negative when equity is negative (e.g. after huge buybacks), which makes the ratio tricky to read.",
        how_to_read="Lower means less reliance on creditors; always compare within the same industry.",
        icon="⚖️",
        tagline="IOUs compared to the owners' stake",
        whats_inside=(
            "Below 1.0×: more owners' equity than total IOUs (conservative balance sheet).",
            "High (3×+): normal for banks, utilities, or debt-heavy industries; worth watching elsewhere.",
            "Negative: usually means big historical losses OR massive share buybacks shrinking book equity.",
        ),
        kind_badge=_CALC_BADGE,
    ),
    "balance_sheet_identity": GlossaryEntry(
        "Balance-sheet check",
        _BALANCE,
        "Accounting's version of gravity: Total Assets MUST equal Total Liabilities + Stockholders' "
        "Equity. Everything the company owns was paid for either by borrowing/owing or by its owners.",
        "A sanity check that all the extracted pieces snap together properly.",
        "Total assets − (Total liabilities + Stockholders' equity)",
        "A small gap usually comes from minority partners' stakes sitting outside the main equity "
        "total. An exact $0 match can also happen when liabilities were inferred as Assets − Equity.",
        icon="🧩",
        tagline="Accounting's version of gravity: Assets = IOUs + Equity",
        whats_inside=(
            "Balances: assets match liabilities + equity within 0.1%.",
            "Gap: usually minority (noncontrolling) interests or special mezzanine equity in the footnotes.",
            "Cannot check: one of the three totals wasn't tagged for that period.",
        ),
        kind_badge=_CALC_BADGE,
    ),
}

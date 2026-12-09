from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

NewMoney = Literal["new", "add", "wait", "top", "benchmark", "cash"]
ExitRule = Literal["hold", "thesis_break"]


@dataclass(frozen=True, kw_only=True)
class PortfolioPolicy:
    name: str
    new_money: NewMoney
    exits: ExitRule = "hold"
    monthly_contribution: float = 1_000.0
    order_fee: float = 15.0
    max_holdings: int = 20
    max_weight: float = 0.10
    # A purchase is limited to max(max_weight x portfolio value, minimum_purchase).
    minimum_purchase: float = 1_000.0
    # None: positions are never sold to reduce their weight; max_weight limits buying only.
    # Otherwise a position above this weight is partly sold back to max_weight.
    trim_above_weight: float | None = None
    benchmark_instrument: str = "IVV"
    # Orders per contribution session for new_money="top".
    top_n: int = 3

    def __post_init__(self) -> None:
        if self.trim_above_weight is not None and self.trim_above_weight <= self.max_weight:
            raise ValueError("trim_above_weight must be greater than max_weight")


MVP_POLICIES: tuple[PortfolioPolicy, ...] = tuple(
    PortfolioPolicy(name=f"{new_money}_{exits}", new_money=new_money, exits=exits)
    for new_money in ("new", "add", "wait")
    for exits in ("hold", "thesis_break")
)

# IBKR Pro Fixed: USD 0.005 per share, minimum USD 1.00 per order (orders under 200 shares).
TOP3_POLICIES: tuple[PortfolioPolicy, ...] = tuple(
    PortfolioPolicy(
        name=f"top3_{exits}", new_money="top", exits=exits, top_n=3, order_fee=1.0, minimum_purchase=300.0
    )
    for exits in ("hold", "thesis_break")
)

CONTROL_POLICIES: tuple[PortfolioPolicy, ...] = (
    PortfolioPolicy(name="ivv_monthly", new_money="benchmark"),
    PortfolioPolicy(name="cash", new_money="cash"),
)

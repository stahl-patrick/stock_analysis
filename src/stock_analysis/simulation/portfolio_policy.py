from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

NewMoney = Literal["new", "add", "wait", "benchmark", "cash"]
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

    def __post_init__(self) -> None:
        if self.trim_above_weight is not None and self.trim_above_weight <= self.max_weight:
            raise ValueError("trim_above_weight must be greater than max_weight")


MVP_POLICIES: tuple[PortfolioPolicy, ...] = tuple(
    PortfolioPolicy(name=f"{new_money}_{exits}", new_money=new_money, exits=exits)
    for new_money in ("new", "add", "wait")
    for exits in ("hold", "thesis_break")
)

CONTROL_POLICIES: tuple[PortfolioPolicy, ...] = (
    PortfolioPolicy(name="ivv_monthly", new_money="benchmark"),
    PortfolioPolicy(name="cash", new_money="cash"),
)

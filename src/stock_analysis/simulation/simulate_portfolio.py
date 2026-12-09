from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import polars as pl

from stock_analysis.simulation.portfolio_policy import PortfolioPolicy

_TOLERANCE = 1e-6

_ORDER_SCHEMA = {
    "policy": pl.String,
    "decision_date": pl.Date,
    "execution_date": pl.Date,
    "instrument_id": pl.String,
    "ticker": pl.String,
    "side": pl.String,
    "status": pl.String,
    "quantity": pl.Float64,
    "price": pl.Float64,
    "gross_amount": pl.Float64,
    "fee": pl.Float64,
    "cash_effect": pl.Float64,
    "reason": pl.String,
    "retries": pl.Int64,
}
_LEDGER_SCHEMA = {
    "policy": pl.String,
    "date": pl.Date,
    "type": pl.String,
    "instrument_id": pl.String,
    "amount": pl.Float64,
    "cash_after": pl.Float64,
    "note": pl.String,
}
_POSITION_SCHEMA = {
    "policy": pl.String,
    "date": pl.Date,
    "instrument_id": pl.String,
    "ticker": pl.String,
    "shares": pl.Float64,
    "close": pl.Float64,
    "value": pl.Float64,
    "weight": pl.Float64,
    "stale": pl.Boolean,
    "unresolved": pl.Boolean,
}
_VALUE_SCHEMA = {
    "policy": pl.String,
    "date": pl.Date,
    "cash": pl.Float64,
    "positions_value": pl.Float64,
    "total_value": pl.Float64,
    "cumulative_contributions": pl.Float64,
    "holding_count": pl.Int64,
    "max_weight": pl.Float64,
    "stale_count": pl.Int64,
    "unresolved_count": pl.Int64,
}


@dataclass(frozen=True)
class SimulationResult:
    orders: pl.DataFrame
    cash_ledger: pl.DataFrame
    positions: pl.DataFrame
    portfolio_values: pl.DataFrame


@dataclass
class _Order:
    decision_date: date
    instrument_id: str
    ticker: str | None
    side: str
    budget: float
    reason: str
    retries: int = 0
    quantity: float | None = None  # sells only; None sells the whole position


@dataclass
class _Book:
    cash: float = 0.0
    contributions: float = 0.0
    shares: dict[str, float] = field(default_factory=dict)
    tickers: dict[str, str | None] = field(default_factory=dict)
    last_close: dict[str, float] = field(default_factory=dict)
    unresolved: set[str] = field(default_factory=set)
    orders: list[dict[str, Any]] = field(default_factory=list)
    ledger: list[dict[str, Any]] = field(default_factory=list)


def simulate_portfolio(
    policy: PortfolioPolicy,
    prices: pl.DataFrame,
    delistings: pl.DataFrame,
    *,
    strategy_state: pl.DataFrame | None = None,
    decisions: pl.DataFrame | None = None,
    start_date: date,
    end_date: date,
) -> SimulationResult:
    """Simulate one policy over the benchmark's trading sessions in [start_date, end_date].

    Orders are decided at a session's close and executed at the next session's open.
    """
    in_range = prices.filter(pl.col("trade_date").is_between(start_date, end_date))
    sessions = (
        in_range.filter(pl.col("instrument_id") == policy.benchmark_instrument)
        .get_column("trade_date")
        .unique()
        .sort()
        .to_list()
    )
    contribution_dates = set(
        pl.Series("trade_date", sessions, dtype=pl.Date)
        .to_frame()
        .group_by(
            pl.col("trade_date").dt.year().alias("year"),
            pl.col("trade_date").dt.month().alias("month"),
        )
        .agg(pl.col("trade_date").min())
        .get_column("trade_date")
        .to_list()
    )
    prices_by_date = {
        key[0]: frame
        for key, frame in in_range.with_columns(
            pl.col("split_ratio").fill_null(1.0),
            pl.col("cash_dividend").fill_null(0.0),
        )
        .partition_by("trade_date", as_dict=True)
        .items()
    }
    delisting_by_id = {row["instrument_id"]: row for row in delistings.iter_rows(named=True)}
    state_by_date = _partition_by_date(strategy_state)
    decisions_by_date = _partition_by_date(decisions)

    book = _Book()
    pending: list[_Order] = []
    position_rows: list[dict[str, Any]] = []
    value_rows: list[dict[str, Any]] = []

    for session in sessions:
        needed = set(book.shares) | {order.instrument_id for order in pending}
        needed.add(policy.benchmark_instrument)
        day = prices_by_date[session].filter(pl.col("instrument_id").is_in(needed))
        rows = {row["instrument_id"]: row for row in day.iter_rows(named=True)}

        _apply_corporate_actions(book, session, rows)
        contributed = session in contribution_dates
        if contributed:
            book.cash += policy.monthly_contribution
            book.contributions += policy.monthly_contribution
            _log(book, session, "contribution", None, policy.monthly_contribution)
        pending = _execute_orders(policy, book, session, rows, pending)

        _settle_delistings(book, session, rows, delisting_by_id)
        for instrument_id in book.shares:
            row = rows.get(instrument_id)
            if row is not None and row["close"] is not None:
                book.last_close[instrument_id] = row["close"]
                book.tickers[instrument_id] = row["ticker"]
        position_rows_today, positions_value = _value_positions(book, session, rows)
        total_value = book.cash + positions_value
        assert abs(total_value - (book.cash + sum(r["value"] for r in position_rows_today))) < _TOLERANCE
        assert book.cash >= -_TOLERANCE, f"negative cash on {session}"
        for position in position_rows_today:
            position["weight"] = position["value"] / total_value if total_value > 0 else 0.0
        position_rows.extend(position_rows_today)
        value_rows.append(
            {
                "date": session,
                "cash": book.cash,
                "positions_value": positions_value,
                "total_value": total_value,
                "cumulative_contributions": book.contributions,
                "holding_count": len(position_rows_today),
                "max_weight": max((p["weight"] for p in position_rows_today), default=0.0),
                "stale_count": sum(p["stale"] for p in position_rows_today),
                "unresolved_count": sum(p["unresolved"] for p in position_rows_today),
            }
        )

        pending.extend(
            _decide_orders(
                policy,
                book,
                session,
                rows,
                contributed=contributed,
                positions=position_rows_today,
                total_value=total_value,
                carried=pending,
                state=state_by_date.get(session, _empty(strategy_state)),
                decisions=decisions_by_date.get(session, _empty(decisions)),
            )
        )

    return SimulationResult(
        orders=_frame(book.orders, _ORDER_SCHEMA, policy),
        cash_ledger=_frame(book.ledger, _LEDGER_SCHEMA, policy),
        positions=_frame(position_rows, _POSITION_SCHEMA, policy),
        portfolio_values=_frame(value_rows, _VALUE_SCHEMA, policy),
    )


def _partition_by_date(frame: pl.DataFrame | None) -> dict[date, pl.DataFrame]:
    if frame is None or frame.is_empty():
        return {}
    return {key[0]: part for key, part in frame.partition_by("as_of_date", as_dict=True).items()}


def _empty(frame: pl.DataFrame | None) -> pl.DataFrame:
    return pl.DataFrame() if frame is None else frame.clear()


def _frame(rows: list[dict[str, Any]], schema: dict[str, Any], policy: PortfolioPolicy) -> pl.DataFrame:
    return pl.DataFrame([{"policy": policy.name, **row} for row in rows], schema=schema)


def _log(
    book: _Book,
    session: date,
    kind: str,
    instrument_id: str | None,
    amount: float,
    note: str | None = None,
) -> None:
    book.ledger.append(
        {
            "date": session,
            "type": kind,
            "instrument_id": instrument_id,
            "amount": amount,
            "cash_after": book.cash,
            "note": note,
        }
    )


def _apply_corporate_actions(book: _Book, session: date, rows: dict[str, dict[str, Any]]) -> None:
    for instrument_id, shares in list(book.shares.items()):
        row = rows.get(instrument_id)
        if row is None:
            continue
        dividend = shares * row["cash_dividend"]
        if dividend:
            book.cash += dividend
            _log(book, session, "dividend", instrument_id, dividend)
        unhandled = row["unhandled_actions"]
        if unhandled:
            _log(book, session, "unhandled_action", instrument_id, 0.0, ", ".join(unhandled))
        else:
            book.shares[instrument_id] = shares * row["split_ratio"]


def _execute_orders(
    policy: PortfolioPolicy,
    book: _Book,
    session: date,
    rows: dict[str, dict[str, Any]],
    pending: list[_Order],
) -> list[_Order]:
    still_pending: list[_Order] = []
    for order in (o for o in pending if o.side == "sell"):
        row = rows.get(order.instrument_id)
        if order.instrument_id not in book.shares:
            _record_order(book, order, session, "cancelled", reason="not_held")
        elif row is None or row["open"] is None:
            order.retries += 1
            still_pending.append(order)
        else:
            held = book.shares[order.instrument_id]
            shares = held if order.quantity is None else min(order.quantity, held)
            if shares >= held:
                del book.shares[order.instrument_id]
                book.unresolved.discard(order.instrument_id)
            else:
                book.shares[order.instrument_id] = held - shares
            gross = shares * row["open"]
            book.cash += gross - policy.order_fee
            _record_order(book, order, session, "filled", shares, row["open"], gross, policy.order_fee)
            _log(book, session, "sell", order.instrument_id, gross - policy.order_fee)
    for order in (o for o in pending if o.side == "buy"):
        row = rows.get(order.instrument_id)
        if row is None or row["open"] is None:
            _record_order(book, order, session, "cancelled", reason="no_price")
            continue
        quantity = math.floor((min(order.budget, book.cash) - policy.order_fee) / row["open"] + 1e-9)
        if quantity < 1:
            _record_order(book, order, session, "cancelled", reason="unaffordable")
            continue
        gross = quantity * row["open"]
        book.cash -= gross + policy.order_fee
        book.shares[order.instrument_id] = book.shares.get(order.instrument_id, 0.0) + quantity
        book.tickers[order.instrument_id] = row["ticker"]
        book.last_close.setdefault(order.instrument_id, row["open"])
        _record_order(book, order, session, "filled", quantity, row["open"], gross, policy.order_fee)
        _log(book, session, "buy", order.instrument_id, -(gross + policy.order_fee))
    return still_pending


def _record_order(
    book: _Book,
    order: _Order,
    session: date,
    status: str,
    quantity: float = 0.0,
    price: float | None = None,
    gross: float = 0.0,
    fee: float = 0.0,
    reason: str | None = None,
) -> None:
    filled = status == "filled"
    sign = 1.0 if order.side == "sell" else -1.0
    book.orders.append(
        {
            "decision_date": order.decision_date,
            "execution_date": session if filled else None,
            "instrument_id": order.instrument_id,
            "ticker": order.ticker,
            "side": order.side,
            "status": status,
            "quantity": quantity,
            "price": price,
            "gross_amount": gross,
            "fee": fee,
            "cash_effect": sign * gross - fee if filled else 0.0,
            "reason": order.reason if filled else reason,
            "retries": order.retries,
        }
    )


def _settle_delistings(
    book: _Book,
    session: date,
    rows: dict[str, dict[str, Any]],
    delisting_by_id: dict[str, dict[str, Any]],
) -> None:
    for instrument_id in list(book.shares):
        delisting = delisting_by_id.get(instrument_id)
        if instrument_id in rows or delisting is None or delisting["end_date"] > session:
            continue
        value = delisting["delisting_value"]
        if value is None:
            book.unresolved.add(instrument_id)
            continue
        shares = book.shares.pop(instrument_id)
        gross = shares * value
        book.cash += gross
        _log(book, session, "delisting", instrument_id, gross)
        book.orders.append(
            {
                "decision_date": session,
                "execution_date": session,
                "instrument_id": instrument_id,
                "ticker": book.tickers.get(instrument_id),
                "side": "delisting",
                "status": "filled",
                "quantity": shares,
                "price": value,
                "gross_amount": gross,
                "fee": 0.0,
                "cash_effect": gross,
                "reason": "delisting_value",
                "retries": 0,
            }
        )


def _value_positions(
    book: _Book, session: date, rows: dict[str, dict[str, Any]]
) -> tuple[list[dict[str, Any]], float]:
    positions = []
    for instrument_id, shares in book.shares.items():
        row = rows.get(instrument_id)
        stale = row is None or row["close"] is None
        close = book.last_close[instrument_id] if stale else row["close"]
        positions.append(
            {
                "date": session,
                "instrument_id": instrument_id,
                "ticker": book.tickers.get(instrument_id),
                "shares": shares,
                "close": close,
                "value": shares * close,
                "weight": 0.0,
                "stale": stale,
                "unresolved": instrument_id in book.unresolved,
            }
        )
    return positions, sum(p["value"] for p in positions)


def _decide_orders(
    policy: PortfolioPolicy,
    book: _Book,
    session: date,
    rows: dict[str, dict[str, Any]],
    *,
    contributed: bool,
    positions: list[dict[str, Any]],
    total_value: float,
    carried: list[_Order],
    state: pl.DataFrame,
    decisions: pl.DataFrame,
) -> list[_Order]:
    if policy.new_money == "cash":
        return []
    if policy.new_money == "benchmark":
        benchmark = rows.get(policy.benchmark_instrument)
        if not contributed or book.cash <= 0:
            return []
        ticker = benchmark["ticker"] if benchmark is not None else None
        return [
            _Order(session, policy.benchmark_instrument, ticker, "buy", book.cash, "benchmark_contribution")
        ]

    values = {p["instrument_id"]: p["value"] for p in positions}
    exits = _decide_strategy_exits(
        policy, session, holdings=dict(book.shares), values=values, state=state, decisions=decisions
    )
    already_selling = {o.instrument_id for o in carried if o.side == "sell"}
    selling = already_selling | {o.instrument_id for o in exits}
    reserved = 0.0
    buys = []
    for order in _decide_strategy_buys(
        policy,
        session,
        holdings=dict(book.shares),
        values=values,
        portfolio_value=total_value,
        cash_available=book.cash,
        contributed=contributed,
        selling=selling,
        state=state,
        decisions=decisions,
    ):
        order.budget = min(order.budget, book.cash - reserved)
        if order.budget <= 0:
            continue
        reserved += order.budget
        buys.append(order)
    trims = _decide_trims(policy, session, positions=positions, total_value=total_value, selling=selling)
    sells = [o for o in exits if o.instrument_id not in already_selling]
    return sells + trims + buys


def _decide_trims(
    policy: PortfolioPolicy,
    session: date,
    *,
    positions: list[dict[str, Any]],
    total_value: float,
    selling: set[str],
) -> list[_Order]:
    """Partial sells bringing positions above trim_above_weight back to max_weight at the close."""
    if policy.trim_above_weight is None or total_value <= 0:
        return []
    orders = []
    for position in positions:
        if position["instrument_id"] in selling or position["weight"] <= policy.trim_above_weight:
            continue
        excess = position["value"] - policy.max_weight * total_value
        quantity = math.floor(excess / position["close"] + 1e-9)
        if quantity < 1:
            continue
        reason = (
            f"trim: weight {position['weight']:.1%} > {policy.trim_above_weight:.1%}, "
            f"back to {policy.max_weight:.1%}"
        )
        order = _Order(
            session, position["instrument_id"], position["ticker"], "sell", excess, reason, quantity=float(quantity)
        )
        orders.append(order)
    return orders


def _decide_strategy_exits(
    policy: PortfolioPolicy,
    session: date,
    *,
    holdings: dict[str, float],
    values: dict[str, float],
    state: pl.DataFrame,
    decisions: pl.DataFrame,
) -> list[_Order]:
    """Return sell orders for the next open: exit_veto always, exit_thesis_break if policy.exits says so.

    Inputs are the held instrument shares and close values, plus the strategy_state and
    decision rows whose as_of_date is `session`. The whole position is sold.
    """
    if decisions.is_empty() or not holdings:
        return []
    kinds = ["exit_veto"] + (["exit_thesis_break"] if policy.exits == "thesis_break" else [])
    tickers = _tickers(state)
    orders: dict[str, _Order] = {}
    for row in decisions.filter(pl.col("decision").is_in(kinds)).sort("cik", "decision").iter_rows(named=True):
        instrument_id = str(row["cik"])
        # exit_veto sorts after exit_thesis_break; the stronger reason replaces the weaker one.
        if instrument_id in holdings:
            orders[instrument_id] = _Order(
                session,
                instrument_id,
                tickers.get(instrument_id) or row.get("ticker"),
                "sell",
                values.get(instrument_id, 0.0),
                f"{row['decision']}: {row['reason']}",
            )
    return list(orders.values())


def _tickers(state: pl.DataFrame) -> dict[str, str | None]:
    if state.is_empty() or "ticker" not in state.columns:
        return {}
    return {str(cik): ticker for cik, ticker in state.select("cik", "ticker").iter_rows()}


def _decide_strategy_buys(
    policy: PortfolioPolicy,
    session: date,
    *,
    holdings: dict[str, float],
    values: dict[str, float],
    portfolio_value: float,
    cash_available: float,
    contributed: bool,
    selling: set[str],
    state: pl.DataFrame,
    decisions: pl.DataFrame,
) -> list[_Order]:
    """Return buy orders for the next open following policy.new_money (new, add, wait or top).

    `cash_available` is cash net of budgets already reserved, so the simulator clips the
    returned budgets in order to what the portfolio can still pay. `selling` holds the
    instruments sold at the next open; they are not bought. Only `buyable` companies with a
    close are candidates, ranked by score_percentile descending then cik.

    Purchase limit per company: L = max(max_weight x portfolio_value, minimum_purchase). A new
    position's budget is at most L and an add's budget at most L minus the current value.
    Every budget is at least minimum_purchase, so the order fee stays at or below
    fee / minimum_purchase (1.5% for USD 15 on USD 1,000); this clarifies the approved plan.
    A candidate is affordable when budget - order_fee covers one whole share at its
    decision-day raw_close.

    - new: contribution sessions only; the first affordable company not held, budget min(cash, L).
      At max_holdings it behaves as add.
    - add: contribution sessions only; the held buyable company with the smallest value below L
      (tie: instrument_id) whose budget is at least minimum_purchase and affordable; otherwise
      the new choice while holdings < max_holdings; otherwise cash is kept.
    - wait: every session, only opportunity_active companies, in ranking order; held companies
      get headroom L - value, new ones headroom L while holdings stay below max_holdings. Several
      orders are allowed while cash lasts.
    - top: contribution sessions only; up to top_n orders for the highest-ranked companies with
      headroom (held: L - value; new: L while holdings stay below max_holdings), each budget
      at most cash / top_n. Unaffordable companies are skipped for the next in rank.
    """
    if state.is_empty() or policy.new_money not in ("new", "add", "wait", "top"):
        return []
    limit = max(policy.max_weight * portfolio_value, policy.minimum_purchase)
    candidates = (
        state.filter(
            (pl.col("buyable") == True)  # noqa: E712
            & pl.col("raw_close").is_not_null()
            & ~pl.col("cik").cast(pl.String).is_in(list(selling))
            & ((pl.col("opportunity_active") == True) if policy.new_money == "wait" else pl.lit(True))  # noqa: E712
        )
        .with_columns(pl.col("cik").cast(pl.String))
        .sort(["score_percentile", "cik"], descending=[True, False], nulls_last=True)
        .to_dicts()
    )

    def affordable(row: dict[str, Any], budget: float) -> bool:
        return budget >= policy.minimum_purchase and budget - policy.order_fee >= row["raw_close"]

    def buy(row: dict[str, Any], budget: float, reason: str) -> _Order:
        return _Order(session, row["cik"], row["ticker"], "buy", budget, reason)

    def percentile_text(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.2f}"

    def new_position() -> list[_Order]:
        budget = min(cash_available, limit)
        for row in candidates:
            if row["cik"] not in holdings and affordable(row, budget):
                reason = f"new: highest-ranked buyable, score percentile {percentile_text(row['score_percentile'])}"
                return [buy(row, budget, reason)]
        return []

    def add_position() -> list[_Order]:
        held = sorted(
            (row for row in candidates if row["cik"] in holdings and values.get(row["cik"], 0.0) < limit),
            key=lambda row: (values.get(row["cik"], 0.0), row["cik"]),
        )
        for row in held:
            value = values.get(row["cik"], 0.0)
            budget = min(cash_available, limit - value)
            if affordable(row, budget):
                return [buy(row, budget, f"add: smallest holding {(limit - value) / limit:.1%} below limit")]
        return new_position() if len(holdings) < policy.max_holdings else []

    if policy.new_money == "wait":
        orders: list[_Order] = []
        remaining = cash_available
        new_count = 0
        for row in candidates:
            if remaining < policy.minimum_purchase:
                break
            is_held = row["cik"] in holdings
            if not is_held and len(holdings) + new_count >= policy.max_holdings:
                continue
            headroom = limit - values.get(row["cik"], 0.0) if is_held else limit
            budget = min(remaining, headroom)
            if not affordable(row, budget):
                continue
            reason = (
                f"wait: opportunity, FCF yield {row['fcf_yield']:.1%} >= "
                f"own 3y p80 {row['fcf_yield_p80_3y']:.1%}"
            )
            orders.append(buy(row, budget, reason))
            remaining -= budget
            new_count += not is_held
        return orders

    if not contributed:
        return []
    if policy.new_money == "top":
        orders = []
        share = cash_available / policy.top_n
        new_count = 0
        for row in candidates:
            if len(orders) == policy.top_n:
                break
            is_held = row["cik"] in holdings
            if not is_held and len(holdings) + new_count >= policy.max_holdings:
                continue
            budget = min(share, limit - values.get(row["cik"], 0.0) if is_held else limit)
            if not affordable(row, budget):
                continue
            reason = (
                f"top{policy.top_n}: pick {len(orders) + 1}, "
                f"score percentile {percentile_text(row['score_percentile'])}"
            )
            orders.append(buy(row, budget, reason))
            new_count += not is_held
        return orders
    if policy.new_money == "new" and len(holdings) < policy.max_holdings:
        return new_position()
    return add_position()

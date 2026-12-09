from __future__ import annotations

import importlib
from dataclasses import replace
from datetime import date

import polars as pl
import pytest

from stock_analysis.simulation.portfolio_policy import (
    CONTROL_POLICIES,
    MVP_POLICIES,
    PortfolioPolicy,
)
from stock_analysis.simulation.simulate_portfolio import simulate_portfolio

IVV_MONTHLY, CASH = CONTROL_POLICIES
simulation_module = importlib.import_module("stock_analysis.simulation.simulate_portfolio")
START, END = date(2024, 1, 1), date(2024, 12, 31)
EMPTY_DELISTINGS = pl.DataFrame(
    schema={
        "instrument_id": pl.String,
        "ticker": pl.String,
        "end_date": pl.Date,
        "delisting_value": pl.Float64,
        "last_trade_date": pl.Date,
    }
)


def _prices(rows: list[dict]) -> pl.DataFrame:
    defaults = {
        "instrument_id": "IVV",
        "ticker": "IVV",
        "split_ratio": 1.0,
        "cash_dividend": 0.0,
        "unhandled_actions": [],
    }
    return pl.DataFrame(
        [{**defaults, **row} for row in rows],
        schema={
            "instrument_id": pl.String,
            "ticker": pl.String,
            "trade_date": pl.Date,
            "open": pl.Float64,
            "close": pl.Float64,
            "split_ratio": pl.Float64,
            "cash_dividend": pl.Float64,
            "unhandled_actions": pl.List(pl.String),
        },
    )


def _ivv(days: list[date], open_: float = 100.0, close: float = 100.0) -> list[dict]:
    return [{"trade_date": d, "open": open_, "close": close} for d in days]


def _run(policy: PortfolioPolicy, prices: pl.DataFrame, delistings: pl.DataFrame = EMPTY_DELISTINGS):
    return simulate_portfolio(policy, prices, delistings, start_date=START, end_date=END)


def test_benchmark_purchase_whole_units_and_fee() -> None:
    prices = _prices(_ivv([date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]))
    result = _run(IVV_MONTHLY, prices)

    order = result.orders.row(0, named=True)
    assert (order["status"], order["quantity"], order["gross_amount"], order["fee"]) == ("filled", 9.0, 900.0, 15.0)
    assert order["cash_effect"] == -915.0
    assert order["decision_date"] == date(2024, 1, 2)
    assert order["execution_date"] == date(2024, 1, 3)
    assert result.portfolio_values["cash"].to_list() == [1000.0, 85.0, 85.0]
    assert result.cash_ledger["type"].to_list() == ["contribution", "buy"]
    assert result.positions.filter(pl.col("date") == date(2024, 1, 4))["shares"].to_list() == [9.0]


def test_cash_control_accumulates_contributions_without_orders() -> None:
    days = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 2, 1), date(2024, 2, 2)]
    result = _run(CASH, _prices(_ivv(days)))

    assert result.orders.is_empty()
    assert result.portfolio_values["cash"].to_list() == [1000.0, 1000.0, 2000.0, 2000.0]
    assert result.positions.is_empty()


def test_dividend_on_pre_split_shares_then_split() -> None:
    days = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    rows = _ivv(days[:2]) + [
        {"trade_date": days[2], "open": 50.0, "close": 50.0, "split_ratio": 2.0, "cash_dividend": 1.0}
    ]
    result = _run(IVV_MONTHLY, _prices(rows))

    last = result.positions.filter(pl.col("date") == days[2]).row(0, named=True)
    assert last["shares"] == 18.0
    assert result.cash_ledger.filter(pl.col("type") == "dividend")["amount"].to_list() == [9.0]
    values = result.portfolio_values["total_value"].to_list()
    assert values == [1000.0, 985.0, 985.0 + 9.0]


def test_unhandled_action_keeps_shares_and_is_logged() -> None:
    days = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    rows = _ivv(days[:2]) + [
        {"trade_date": days[2], "open": 50.0, "close": 50.0, "split_ratio": 2.0, "unhandled_actions": ["spinoff"]}
    ]
    result = _run(IVV_MONTHLY, _prices(rows))

    assert result.positions.filter(pl.col("date") == days[2])["shares"].to_list() == [9.0]
    logged = result.cash_ledger.filter(pl.col("type") == "unhandled_action").row(0, named=True)
    assert (logged["amount"], logged["note"]) == (0.0, "spinoff")


def test_missing_open_cancels_buy_without_fee() -> None:
    rows = _ivv([date(2024, 1, 2), date(2024, 1, 4)])
    rows.insert(1, {"trade_date": date(2024, 1, 3), "open": None, "close": 100.0})
    result = _run(IVV_MONTHLY, _prices(rows))

    order = result.orders.row(0, named=True)
    assert (order["status"], order["reason"], order["fee"], order["execution_date"]) == (
        "cancelled",
        "no_price",
        0.0,
        None,
    )
    assert result.portfolio_values["cash"].to_list() == [1000.0, 1000.0, 1000.0]
    assert "buy" not in result.cash_ledger["type"].to_list()


def test_unaffordable_buy_is_cancelled() -> None:
    days = [date(2024, 1, 2), date(2024, 1, 3)]
    result = _run(IVV_MONTHLY, _prices(_ivv(days, open_=2_000.0, close=2_000.0)))

    order = result.orders.row(0, named=True)
    assert (order["status"], order["reason"]) == ("cancelled", "unaffordable")
    assert result.portfolio_values["cash"].to_list() == [1000.0, 1000.0]


def test_constant_prices_and_zero_fees_give_zero_investment_return() -> None:
    days = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 2, 1), date(2024, 2, 2), date(2024, 3, 1), date(2024, 3, 4)]
    policy = replace(IVV_MONTHLY, order_fee=0.0)
    result = _run(policy, _prices(_ivv(days)))

    values = result.portfolio_values
    assert values["cumulative_contributions"].to_list() == [1000.0, 1000.0, 2000.0, 2000.0, 3000.0, 3000.0]
    assert values["total_value"].to_list() == pytest.approx(values["cumulative_contributions"].to_list())
    assert result.orders["fee"].sum() == 0.0


def _stock_buy_on_first_session(monkeypatch: pytest.MonkeyPatch) -> None:
    def buys(policy, session, **_):
        if session != date(2024, 1, 2):
            return []
        return [simulation_module._Order(session, "ABC", "ABC", "buy", 1_000.0, "test")]

    monkeypatch.setattr(simulation_module, "_decide_strategy_buys", buys)
    monkeypatch.setattr(simulation_module, "_decide_strategy_exits", lambda *a, **k: [])


def _delisting_prices() -> pl.DataFrame:
    days = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 5)]
    stock = [
        {"instrument_id": "ABC", "ticker": "ABC", "trade_date": days[0], "open": 10.0, "close": 10.0},
        {"instrument_id": "ABC", "ticker": "ABC", "trade_date": days[1], "open": 10.0, "close": 11.0},
    ]
    return _prices(_ivv(days) + stock)


def _delisting(value: float | None) -> pl.DataFrame:
    return pl.DataFrame(
        [{"instrument_id": "ABC", "ticker": "ABC", "end_date": date(2024, 1, 4), "delisting_value": value,
          "last_trade_date": date(2024, 1, 3)}],
        schema=EMPTY_DELISTINGS.schema,
    )


def test_delisting_with_value_converts_position_to_cash(monkeypatch: pytest.MonkeyPatch) -> None:
    _stock_buy_on_first_session(monkeypatch)
    result = _run(MVP_POLICIES[0], _delisting_prices(), _delisting(50.0))

    delisted = result.orders.filter(pl.col("side") == "delisting").row(0, named=True)
    assert (delisted["quantity"], delisted["price"], delisted["cash_effect"]) == (98.0, 50.0, 4_900.0)
    values = result.portfolio_values
    assert values["cash"].to_list()[-1] == pytest.approx(5.0 + 4_900.0)
    assert values["holding_count"].to_list() == [0, 1, 0, 0]
    assert values["unresolved_count"].sum() == 0


def test_delisting_without_value_is_unresolved_at_last_close(monkeypatch: pytest.MonkeyPatch) -> None:
    _stock_buy_on_first_session(monkeypatch)
    result = _run(MVP_POLICIES[0], _delisting_prices(), _delisting(None))

    assert result.orders.filter(pl.col("side") == "delisting").is_empty()
    last = result.portfolio_values.row(-1, named=True)
    assert last["unresolved_count"] == 1
    assert last["stale_count"] == 1
    assert last["positions_value"] == pytest.approx(98 * 11.0)
    position = result.positions.row(-1, named=True)
    assert (position["stale"], position["unresolved"], position["close"]) == (True, True, 11.0)


STATE_SCHEMA = {
    "cik": pl.String,
    "ticker": pl.String,
    "as_of_date": pl.Date,
    "score_percentile": pl.Float64,
    "raw_close": pl.Float64,
    "buyable": pl.Boolean,
    "opportunity_active": pl.Boolean,
    "fcf_yield": pl.Float64,
    "fcf_yield_p80_3y": pl.Float64,
}
DECISION_SCHEMA = {
    "cik": pl.String,
    "ticker": pl.String,
    "as_of_date": pl.Date,
    "decision": pl.String,
    "reason": pl.String,
}
DAYS = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 2, 1), date(2024, 2, 2), date(2024, 3, 1), date(2024, 3, 4)]


def _state(rows: list[tuple]) -> pl.DataFrame:
    """Rows are (day, cik, score, buyable[, opportunity_active[, raw_close]])."""
    out = []
    for day, cik, score, buyable, *rest in rows:
        opportunity = rest[0] if rest else False
        raw_close = rest[1] if len(rest) > 1 else 50.0
        out.append(
            {
                "cik": cik,
                "ticker": cik,
                "as_of_date": day,
                "score_percentile": score,
                "raw_close": raw_close,
                "buyable": buyable,
                "opportunity_active": opportunity,
                "fcf_yield": 0.07,
                "fcf_yield_p80_3y": 0.06,
            }
        )
    return pl.DataFrame(out, schema=STATE_SCHEMA)


def _decisions(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {"cik": cik, "ticker": cik, "as_of_date": day, "decision": decision, "reason": reason}
            for day, cik, decision, reason in rows
        ],
        schema=DECISION_SCHEMA,
    )


def _world(days: list[date] = DAYS, ids: tuple[str, ...] = ("A", "B", "C"), price: float = 50.0) -> pl.DataFrame:
    stocks = [
        {"instrument_id": i, "ticker": i, "trade_date": d, "open": price, "close": price} for i in ids for d in days
    ]
    return _prices(_ivv(days) + stocks)


def _strategy(new_money: str, exits: str = "hold", **overrides) -> PortfolioPolicy:
    return PortfolioPolicy(name=f"{new_money}_{exits}", new_money=new_money, exits=exits, **overrides)


def _simulate(policy: PortfolioPolicy, prices: pl.DataFrame, state: pl.DataFrame, decisions: pl.DataFrame | None = None):
    return simulate_portfolio(
        policy,
        prices,
        EMPTY_DELISTINGS,
        strategy_state=state,
        decisions=decisions if decisions is not None else _decisions([]),
        start_date=START,
        end_date=END,
    )


def _placed(result, side: str = "buy") -> list[tuple[date, str]]:
    return result.orders.filter(pl.col("side") == side)[["decision_date", "instrument_id"]].rows()


D1, D2, D3, D4, D5, D6 = DAYS


def test_new_buys_best_buyable_non_held_on_contribution_sessions_only() -> None:
    book = [(d, "A", 0.99, False) for d in DAYS] + [(d, "B", 0.95, True) for d in DAYS]
    state = _state(book + [(d, "C", 0.92, True) for d in DAYS])
    result = _simulate(_strategy("new", monthly_contribution=3_000.0, max_weight=0.5), _world(), state)

    assert _placed(result) == [(D1, "B"), (D3, "C")]
    first = result.orders.row(0, named=True)
    assert first["reason"] == "new: highest-ranked buyable, score percentile 0.95"
    assert first["execution_date"] == D2


def test_new_at_max_holdings_adds_instead() -> None:
    state = _state([(d, "B", 0.95, True) for d in DAYS] + [(d, "C", 0.92, True) for d in DAYS])
    result = _simulate(_strategy("new", max_holdings=1, max_weight=1.0), _world(), state)

    assert _placed(result) == [(D1, "B"), (D3, "B"), (D5, "B")]
    assert result.orders["reason"].str.starts_with("add: smallest holding").to_list() == [False, True, True]


@pytest.mark.parametrize("new_money", ["new", "add", "top"])
def test_buyable_null_percentiles_sort_last_and_execute_with_na_reason(new_money: str) -> None:
    state = _state(
        [(D1, "C", None, True), (D1, "A", None, True), (D1, "B", 0.95, True), (D3, "A", None, True)]
    )
    policy = _strategy(new_money, max_weight=1.0, minimum_purchase=300.0, order_fee=1.0)
    result = _simulate(policy, _world(days=DAYS[:4]), state)

    if new_money == "top":
        assert _placed(result) == [(D1, "B"), (D1, "A"), (D1, "C"), (D3, "A")]
        assert result.orders["reason"].to_list() == [
            "top3: pick 1, score percentile 0.95",
            "top3: pick 2, score percentile n/a",
            "top3: pick 3, score percentile n/a",
            "top3: pick 1, score percentile n/a",
        ]
    else:
        assert _placed(result) == [(D1, "B"), (D3, "A")]
        assert result.orders["reason"].to_list() == [
            "new: highest-ranked buyable, score percentile 0.95",
            "new: highest-ranked buyable, score percentile n/a",
        ]
    assert result.orders["status"].to_list() == ["filled"] * result.orders.height
    assert result.orders["quantity"].min() > 0


def test_add_tops_up_smallest_buyable_holding_and_falls_back_to_new() -> None:
    state = _state(
        [(D1, "A", 0.90, True), (D3, "B", 0.80, True)]
        + [(D5, "A", 0.70, True), (D5, "B", 0.60, True), (D5, "C", 0.99, True)]
    )
    policy = _strategy("add", max_weight=1.0)
    result = _simulate(policy, _world(), state)

    # D3: A is not buyable so no holding qualifies and the new position B is bought.
    # D5: A (19 shares) is smaller than B (20 shares); the unheld C is ranked higher but ignored.
    assert _placed(result) == [(D1, "A"), (D3, "B"), (D5, "A")]
    assert result.orders["reason"].str.starts_with("new").to_list() == [True, True, False]
    assert result.orders["reason"].to_list()[2].startswith("add: smallest holding")

    only_b = state.filter(~((pl.col("as_of_date") == D5) & (pl.col("cik") == "A")))
    assert _placed(_simulate(policy, _world(), only_b))[-1] == (D5, "B")


def test_wait_buys_only_opportunities_several_per_session_and_keeps_cash() -> None:
    state = _state(
        [(D1, "A", 0.99, True, True), (D1, "B", 0.97, True, False), (D1, "C", 0.95, True, True)]
        + [(D4, "B", 0.97, True, True)]
        + [(D5, "B", 0.97, True, False), (D5, "C", 0.95, True, False)]
    )
    result = _simulate(_strategy("wait", monthly_contribution=3_000.0, max_weight=0.5), _world(), state)

    assert _placed(result) == [(D1, "A"), (D1, "C"), (D4, "B")]
    assert result.orders["reason"][0] == "wait: opportunity, FCF yield 7.0% >= own 3y p80 6.0%"
    assert result.orders["status"].unique().to_list() == ["filled"]


def test_purchase_limit_minimum_order_and_headroom() -> None:
    policy = _strategy("new")
    state = _state([(D1, "A", 0.9, True), (D1, "B", 0.8, True)])

    def buys(policy=policy, holdings=None, values=None, portfolio_value=50_000.0, cash=20_000.0, state=state):
        return simulation_module._decide_strategy_buys(
            policy,
            D1,
            holdings=holdings or {},
            values=values or {},
            portfolio_value=portfolio_value,
            cash_available=cash,
            contributed=True,
            selling=set(),
            state=state,
            decisions=_decisions([]),
        )

    assert buys()[0].budget == 5_000.0
    assert buys(portfolio_value=5_000.0)[0].budget == 1_000.0
    assert buys(cash=3_000.0)[0].budget == 3_000.0
    assert buys(cash=999.0) == []

    add = _strategy("add")
    held = {"holdings": {"A": 10.0}, "values": {"A": 3_900.0}}
    order = buys(add, **held)[0]
    assert (order.instrument_id, order.budget) == ("A", 1_100.0)
    near_limit = buys(add, holdings={"A": 10.0}, values={"A": 4_500.0})
    assert [(o.instrument_id, o.budget) for o in near_limit] == [("B", 5_000.0)]

    wait = _strategy("wait")
    opportunities = _state([(D1, "A", 0.9, True, True), (D1, "B", 0.8, True, True)])
    orders = buys(wait, cash=5_800.0, holdings={"A": 10.0}, values={"A": 3_900.0}, state=opportunities)
    assert [(o.instrument_id, o.budget) for o in orders] == [("A", 1_100.0), ("B", 4_700.0)]


def test_wait_skips_budget_below_minimum_purchase() -> None:
    state = _state([(D1, "A", 0.9, True, True), (D1, "B", 0.8, True, True)])
    orders = simulation_module._decide_strategy_buys(
        _strategy("wait"),
        D1,
        holdings={"A": 10.0},
        values={"A": 4_500.0},
        portfolio_value=50_000.0,
        cash_available=5_800.0,
        contributed=False,
        selling=set(),
        state=state,
        decisions=_decisions([]),
    )

    assert [(o.instrument_id, o.budget) for o in orders] == [("B", 5_000.0)]


def test_top_splits_contribution_across_top_ranked_names_with_headroom() -> None:
    state = _state(
        [(D1, "A", 0.99, True), (D1, "B", 0.97, True), (D1, "C", 0.95, True, False, 400.0)]
        + [(D1, "D", 0.93, True), (D1, "E", 0.91, True)]
    )
    policy = _strategy("top", max_holdings=3, minimum_purchase=300.0, order_fee=1.0)

    def buys(holdings: dict[str, float], values: dict[str, float], contributed: bool = True) -> list[tuple]:
        orders = simulation_module._decide_strategy_buys(
            policy,
            D1,
            holdings=holdings,
            values=values,
            portfolio_value=10_000.0,
            cash_available=1_200.0,
            contributed=contributed,
            selling=set(),
            state=state,
            decisions=_decisions([]),
        )
        return [(o.instrument_id, o.budget) for o in orders]

    # C cannot afford one share from a 400 budget; E is not reached.
    assert buys({}, {}) == [("A", 400.0), ("B", 400.0), ("D", 400.0)]
    # A is at its 1,000 limit, B has 350 headroom; at max_holdings only held names are topped up.
    held = buys({"A": 20.0, "B": 13.0, "X": 1.0}, {"A": 1_000.0, "B": 650.0, "X": 50.0})
    assert held == [("B", 350.0)]
    assert buys({}, {}, contributed=False) == []


def test_unaffordable_candidate_is_skipped_for_the_next_one() -> None:
    def pick(top_close: float) -> list[str]:
        state = _state([(D1, "A", 0.9, True, False, top_close), (D1, "B", 0.8, True, False, 50.0)])
        orders = simulation_module._decide_strategy_buys(
            _strategy("new"),
            D1,
            holdings={},
            values={},
            portfolio_value=1_000.0,
            cash_available=1_000.0,
            contributed=True,
            selling=set(),
            state=state,
            decisions=_decisions([]),
        )
        return [o.instrument_id for o in orders]

    assert pick(985.0) == ["A"]
    assert pick(985.01) == ["B"]


def test_exit_rules_by_policy_and_held_status() -> None:
    decisions = _decisions(
        [
            (D1, "A", "exit_veto", "red flags: beneish_m_score_flag"),
            (D1, "B", "exit_thesis_break", "score percentile 0.31 < 0.50"),
            (D1, "C", "exit_veto", "red flags: altman_z_score_flag"),
            (D1, "A", "opportunity", "ignored"),
        ]
    )

    def sells(exits: str) -> list[tuple[str, str, str, float]]:
        orders = simulation_module._decide_strategy_exits(
            _strategy("new", exits),
            D1,
            holdings={"A": 3.0, "B": 2.0},
            values={"A": 150.0, "B": 100.0},
            state=_state([]),
            decisions=decisions,
        )
        return [(o.instrument_id, o.side, o.reason, o.quantity) for o in orders]

    assert sells("hold") == [("A", "sell", "exit_veto: red flags: beneish_m_score_flag", None)]
    assert sells("thesis_break") == [
        ("A", "sell", "exit_veto: red flags: beneish_m_score_flag", None),
        ("B", "sell", "exit_thesis_break: score percentile 0.31 < 0.50", None),
    ]


def test_exit_sells_whole_position_and_blocks_buying_it() -> None:
    state = _state([(D1, "A", 0.9, True, True), (D4, "A", 0.9, True, True)])
    decisions = _decisions([(D4, "A", "exit_veto", "red flags: x")])
    result = _simulate(_strategy("wait", monthly_contribution=3_000.0, max_weight=0.5), _world(), state, decisions)

    assert _placed(result) == [(D1, "A")]
    sell = result.orders.filter(pl.col("side") == "sell").row(0, named=True)
    assert (sell["status"], sell["decision_date"], sell["execution_date"]) == ("filled", D4, D5)
    assert sell["reason"] == "exit_veto: red flags: x"
    assert result.positions.filter(pl.col("date") == D5).is_empty()


def test_decisions_after_a_session_do_not_change_earlier_orders() -> None:
    state = _state(
        [(d, c, s, True, True) for d in DAYS for c, s in (("A", 0.99), ("B", 0.9))]
    )
    later_state = state.with_columns(
        pl.when(pl.col("as_of_date") > D3).then(pl.lit(False)).otherwise(pl.col("buyable")).alias("buyable"),
        pl.when(pl.col("as_of_date") > D3).then(1.0 - pl.col("score_percentile")).otherwise(pl.col("score_percentile")).alias("score_percentile"),
    )
    decisions = _decisions([(D2, "A", "exit_veto", "red flags: x")])
    later_decisions = _decisions([(D2, "A", "exit_veto", "red flags: x"), (D4, "B", "exit_veto", "later")])
    policy = _strategy("wait", monthly_contribution=3_000.0, max_weight=0.5)

    base = _simulate(policy, _world(), state, decisions)
    altered = _simulate(policy, _world(), later_state, later_decisions)

    def upto(result):
        return result.orders.filter(pl.col("decision_date") <= D3)

    assert not upto(base).is_empty()
    assert upto(base).equals(upto(altered))
    assert not base.orders.equals(altered.orders)


def _trim_world(*, trim: float | None):
    days = [D1, D2, date(2024, 1, 4), date(2024, 1, 5)]
    stock = [
        {"instrument_id": "A", "ticker": "A", "trade_date": d, "open": o, "close": c}
        for d, o, c in zip(days, (50.0, 50.0, 80.0, 85.0), (50.0, 50.0, 80.0, 85.0))
    ]
    policy = _strategy("new", monthly_contribution=10_000.0, max_weight=0.5, trim_above_weight=trim)
    return _simulate(policy, _prices(_ivv(days) + stock), _state([(D1, "A", 0.9, True)]))


def test_trim_sells_whole_shares_back_to_max_weight_at_next_open() -> None:
    result = _trim_world(trim=0.6)

    trim = result.orders.filter(pl.col("side") == "sell").row(0, named=True)
    assert (trim["decision_date"], trim["execution_date"]) == (date(2024, 1, 4), date(2024, 1, 5))
    assert (trim["quantity"], trim["price"], trim["fee"]) == (18.0, 85.0, 15.0)
    assert trim["reason"] == "trim: weight 61.1% > 60.0%, back to 50.0%"
    assert result.positions.filter(pl.col("date") == date(2024, 1, 5))["shares"].to_list() == [81.0]
    assert result.orders.filter(pl.col("side") == "sell").height == 1


def test_no_trim_by_default_lets_the_position_run() -> None:
    result = _trim_world(trim=None)

    assert result.orders.filter(pl.col("side") == "sell").is_empty()
    assert result.positions["shares"].unique().to_list() == [99.0]


def test_trim_threshold_must_exceed_max_weight() -> None:
    with pytest.raises(ValueError):
        PortfolioPolicy(name="bad", new_money="new", max_weight=0.10, trim_above_weight=0.10)
    assert all(p.trim_above_weight is None for p in MVP_POLICIES + CONTROL_POLICIES)

"""Independent EOD pullback observation strategy and realistic next-session fills.

Not copied from any paid condition-search formula. It is a new hypothesis, not
investment advice. A candle at day D can cause entry no earlier than D+1 open.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
import numpy as np
import pandas as pd
from .backtest import metrics


@dataclass(frozen=True)
class SwingSignalConfig:
    pullback_min_pct: float = 2.0
    pullback_max_pct: float = 12.0
    max_daily_rvol: float = 3.0
    min_daily_rvol: float = 0.65
    min_theme_score: float = 35.0
    min_day_turnover: float = 150_000_000


def score_swing(features: pd.DataFrame, config: SwingSignalConfig = SwingSignalConfig()) -> pd.DataFrame:
    d = features.copy()
    valid = d[["ma20", "ma20_prev5", "prior_20d_high", "daily_rvol", "prev_close", "prev_close_3",
               "theme_score", "trend_strength_pct", "pullback_pct"]].notna().all(axis=1)
    d["swing_signal"] = (
        valid & (d["coverage"] >= .80) &
        (d["close"] > d["ma20"]) & (d["ma20"] > d["ma20_prev5"]) &
        d["pullback_pct"].between(config.pullback_min_pct, config.pullback_max_pct) &
        (d["prior_3d_change_pct"] < 0) &
        (d["close"] > d["prev_close"]) & (d["close"] > d["open"]) &
        d["daily_rvol"].between(config.min_daily_rvol, config.max_daily_rvol) &
        (d["turnover_proxy"] >= config.min_day_turnover) &
        (d["theme_score"] >= config.min_theme_score)
    )
    d["swing_score"] = (
        30 * (d["trend_strength_pct"] / 5).clip(0, 1).fillna(0) +
        25 * (d["theme_score"] / 100).clip(0, 1).fillna(0) +
        20 * (d["daily_rvol"] / 2).clip(0, 1).fillna(0) +
        25 * (1 - (d["pullback_pct"] - 5).abs() / 10).clip(0, 1).fillna(0)
    ).round(2)
    return d


@dataclass(frozen=True)
class SwingExecutionConfig:
    initial_cash: float = 10_000_000
    max_position_krw: float = 1_500_000
    max_positions: int = 3
    brokerage_rate: float = 0.00015
    sell_tax_rate: float = 0.0020
    slippage_rate: float = 0.0010
    stop_pct: float = 0.035
    take_pct: float = 0.07
    max_hold_sessions: int = 5
    max_open_gap_pct: float = 0.08  # Do not chase extreme overnight gaps


def _sell(pos: dict, raw: float, reason: str, trading_day, cfg: SwingExecutionConfig, trades: list) -> float:
    price = float(raw) * (1 - cfg.slippage_rate)
    gross_cash = pos["qty"] * price
    revenue = gross_cash * (1 - cfg.brokerage_rate - cfg.sell_tax_rate)
    pnl = revenue - pos["entry_cost"]
    trades.append({"strategy": "swing_pullback", "ticker": pos["ticker"], "theme": pos["theme"],
                   "signal_date": pos["signal_date"], "entry_date": pos["entry_date"],
                   "exit_date": trading_day, "entry_price": pos["entry_price"], "exit_price": price,
                   "qty": pos["qty"], "score": pos["score"], "reason": reason,
                   "net_return_pct": 100 * pnl / pos["entry_cost"], "pnl_krw": pnl})
    return revenue


def _exit(pos, bar, cfg, current_idx):
    stop = pos["entry_price"] * (1 - cfg.stop_pct)
    take = pos["entry_price"] * (1 + cfg.take_pct)
    op = float(bar.open)
    if op <= stop:
        return "stop_gap", op
    if op >= take:
        return "take_gap", op
    # Holding limit is decided before this session: sell at OPEN, never peek
    # into this session's high/low before executing a due exit.
    if current_idx - pos["entry_idx"] >= cfg.max_hold_sessions:
        return "hold_limit_open", op
    # On an OHLC ambiguity we cannot know the intraday path: stop first.
    if float(bar.low) <= stop:
        return "stop", stop
    if float(bar.high) >= take:
        return "take", take
    return None, None


def simulate_swing(features: pd.DataFrame, *, start_date: str | None = None,
                   config: SwingExecutionConfig = SwingExecutionConfig()) -> dict:
    """Unlevered portfolio; no entry late enough to require data past the last day.

    A missing bar for a held stock fails closed (cannot value a suspended stock as
    if it traded). This is intentionally stricter than naive backtest filling.
    """
    if config.max_hold_sessions < 1:
        raise ValueError("max_hold_sessions must be positive")
    d = features.sort_values(["date", "ticker"]).copy()
    all_dates = sorted(d["date"].unique())
    if start_date:
        # Keep history to generate features, but only submit test-period entries.
        allowed = {x for x in all_dates if str(x) >= start_date}
    else:
        allowed = set(all_dates)
    # Need max-hold sessions plus the overnight exit open after entry.
    last_signal_index = len(all_dates) - config.max_hold_sessions - 2
    cash = float(config.initial_cash)
    positions: dict[str, dict] = {}
    pending: list = []
    recent_entries: dict[str, int] = {}
    trades: list[dict] = []
    equity: list[dict] = []
    for idx, day in enumerate(all_dates):
        batch = d[d["date"] == day]
        market = {r.ticker: r for r in batch.itertuples(index=False)}
        for ticker in positions:
            if ticker not in market:
                raise ValueError(f"Missing held ticker daily bar: {ticker} {day}; no stale marking allowed")
        # Existing positions are tested before new entries.
        for ticker, pos in list(positions.items()):
            reason, raw = _exit(pos, market[ticker], config, idx)
            if reason:
                cash += _sell(pos, raw, reason, day, config, trades)
                del positions[ticker]
        # D-1 close produces at earliest a D-open entry. Same-day signal never fills.
        for sign in sorted(pending, key=lambda s: (-float(s.swing_score), s.ticker)):
            ticker = sign.ticker
            if ticker not in market:
                # Can't assume that a suspended/delisted stock could be bought.
                continue
            if ticker in positions or (idx - recent_entries.get(ticker, -10_000) < config.max_hold_sessions) or len(positions) >= config.max_positions:
                continue
            row = market[ticker]
            gap = float(row.open) / float(sign.close) - 1
            if abs(gap) > config.max_open_gap_pct:
                continue
            fill = float(row.open) * (1 + config.slippage_rate)
            qty = math.floor(min(config.max_position_krw, cash) / (fill * (1 + config.brokerage_rate)))
            if qty <= 0:
                continue
            cost = qty * fill * (1 + config.brokerage_rate)
            cash -= cost
            positions[ticker] = {"ticker": ticker, "theme": sign.theme, "signal_date": sign.date,
                                 "entry_date": day, "entry_idx": idx, "entry_price": fill,
                                 "entry_cost": cost, "score": float(sign.swing_score), "qty": qty}
            recent_entries[ticker] = idx
            # A gap/low in the ENTRY session may also trigger a stop.
            reason, raw = _exit(positions[ticker], row, config, idx)
            if reason:
                cash += _sell(positions[ticker], raw, reason, day, config, trades)
                del positions[ticker]
        # Reserve enough future sessions to make the hold-limit exit observable.
        pending = ([r for r in batch.itertuples(index=False) if bool(r.swing_signal)]
                   if day in allowed and idx <= last_signal_index else [])
        # Equity marked at end of each COMPLETE daily bar; costs on unrealized
        # exits are not yet deducted (slightly optimistic interim drawdown).
        marked = cash + sum(pos["qty"] * float(market[ticker].close) for ticker, pos in positions.items())
        equity.append({"ts": str(day), "strategy": "swing_pullback", "equity_krw": marked})
    if positions:
        # Data boundary isn't an executable close. Do not silently fabricate it.
        raise ValueError(f"Backtest ended with {len(positions)} open trades; extend daily history")
    trades_df = pd.DataFrame(trades)
    equity_df = pd.DataFrame(equity)
    return {"strategy": "swing_pullback", "trades": trades_df, "equity": equity_df,
            "metrics": metrics(trades_df, equity_df, config.initial_cash)}


def rank_swing(features: pd.DataFrame, *, as_of: str, limit: int = 10) -> dict:
    """Last EOD decision state, not a live signal or a calibrated probability."""
    cutoff = pd.Timestamp(as_of)
    if cutoff.tzinfo is None:
        raise ValueError("as_of requires explicit timezone")
    cutoff = cutoff.tz_convert("Asia/Seoul")
    if limit < 1 or limit > 100:
        raise ValueError("limit must be in 1..100")
    # Conservative publication delay: the EOD scan runs only after 16:10 KST.
    allowed_date = cutoff.date()
    if (cutoff.hour, cutoff.minute) < (16, 10):
        allowed_date = (cutoff - pd.Timedelta(days=1)).date()
    eligible = features[features["date"] <= allowed_date]
    if eligible.empty:
        return {"as_of": cutoff.isoformat(), "data_status": "NO_PUBLISHED_EOD", "candidates": []}
    # Do not silently emit yesterday's candidates as today's.
    latest_date = max(eligible["date"])
    lag = (allowed_date - latest_date).days
    if lag > 4:
        return {"as_of": cutoff.isoformat(), "signal_date": str(latest_date),
                "data_status": "STALE_HISTORY", "data_age_calendar_days": lag,
                "count": 0, "candidates": [],
                "warning": "Most recent data are too old to emit a current watchlist"}
    selected = eligible[(eligible["date"] == latest_date) & eligible["swing_signal"]].copy()
    selected = selected.sort_values(["swing_score", "ticker"], ascending=[False, True]).head(limit)
    candidates = []
    for r in selected.itertuples(index=False):
        flags = ["STOP_GAP_AND_LIQUIDITY_RISK", "NO_ORDERBOOK_OR_NEWS_CHECK", "BACKTEST_NOT_YET_VALIDATED"]
        if r.members < 3:
            flags.append("NARROW_THEME_OBSERVATION")
        candidates.append({"ticker": r.ticker, "theme": r.theme, "strategy": "swing_pullback",
                           "signal_date": str(r.date), "assumed_available_after_policy": f"{r.date}T16:10:00+09:00",
                           "close": float(r.close), "score_not_win_probability": float(r.swing_score),
                           "daily_rvol": round(float(r.daily_rvol), 2),
                           "pullback_from_prior_20d_high_pct": round(float(r.pullback_pct), 2),
                           "theme_score_observed_universe": round(float(r.theme_score), 2),
                           "turnover_proxy_krw": round(float(r.turnover_proxy)),
                           "reasons": ["20일 이동평균선 상승", "20거래일 최고가 대비 눌림 구간",
                                       "최근 3거래일 하락 이후 양봉 반등"],
                           "risk_flags": flags, "research_status": "WATCH_ONLY_NO_ORDER"})
    return {"as_of": cutoff.isoformat(), "signal_date": str(latest_date),
            "data_status": "HISTORICAL_EOD_RESEARCH", "data_age_calendar_days": lag, "count": len(candidates),
            "candidates": candidates,
            "warning": "16:10 KST is an internal scan policy, not a provider publication guarantee. Not investment advice, probability or real-time price."}

"""Validated KRX regular-session *daily* OHLCV for EOD research.

Daily candle information becomes usable only after the completed session. It is
never used for same-day fills. Corporate-action, delisting, auction and NXT
reconciliation remain external validation gates.
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

DAILY_REQUIRED = {"date", "ticker", "theme", "open", "high", "low", "close", "volume"}


def read_daily(path: str | Path) -> pd.DataFrame:
    return normalize_daily(pd.read_csv(path, dtype={"ticker": str}))


def normalize_daily(frame: pd.DataFrame) -> pd.DataFrame:
    missing = DAILY_REQUIRED - set(frame.columns)
    if missing:
        raise ValueError(f"Missing daily columns: {sorted(missing)}")
    if frame.empty:
        raise ValueError("No daily bars")
    d = frame.copy()
    d["date"] = pd.to_datetime(d["date"], errors="raise").dt.date
    d["ticker"] = d["ticker"].astype(str).str.zfill(6)
    if (~d["ticker"].str.fullmatch(r"\d{6}")).any():
        raise ValueError("Daily ticker must be a six-digit numeric code")
    d["theme"] = d["theme"].astype(str)
    for key in ("open", "high", "low", "close", "volume"):
        d[key] = pd.to_numeric(d[key], errors="raise")
    if d.duplicated(["date", "ticker"]).any():
        raise ValueError("Duplicate daily (date,ticker)")
    if (~np.isfinite(d[["open", "high", "low", "close", "volume"]])).any().any():
        raise ValueError("Non-finite daily OHLCV")
    if ((d[["open", "high", "low", "close"]] <= 0).any(axis=1) | (d["volume"] < 0)).any():
        raise ValueError("Non-positive daily price or negative volume")
    if ((d["low"] > d[["open", "high", "close"]].min(axis=1)) |
            (d["high"] < d[["open", "low", "close"]].max(axis=1))).any():
        raise ValueError("Invalid daily OHLC boundaries")
    return d.sort_values(["date", "ticker"]).reset_index(drop=True)


def build_daily_features(bars: pd.DataFrame, lookback: int = 20) -> pd.DataFrame:
    """Signals use current *completed* close, while baselines exclude that day."""
    if lookback < 10:
        raise ValueError("At least 10 lookback trading sessions required")
    d = bars.sort_values(["ticker", "date"]).copy()
    grouped = d.groupby("ticker", sort=False)
    d["turnover_proxy"] = d["close"] * d["volume"]
    d["ma10"] = grouped["close"].transform(lambda s: s.rolling(10, min_periods=10).mean())
    d["ma20"] = grouped["close"].transform(lambda s: s.rolling(lookback, min_periods=lookback).mean())
    d["ma20_prev5"] = d.groupby("ticker", sort=False)["ma20"].shift(5)
    d["prev_close"] = grouped["close"].shift(1)
    d["prev_close_3"] = grouped["close"].shift(3)
    d["prior_20d_high"] = grouped["high"].transform(
        lambda s: s.shift(1).rolling(lookback, min_periods=lookback).max())
    d["baseline_volume"] = grouped["volume"].transform(
        lambda s: s.shift(1).rolling(lookback, min_periods=lookback).mean())
    d["baseline_turnover"] = grouped["turnover_proxy"].transform(
        lambda s: s.shift(1).rolling(lookback, min_periods=lookback).mean())
    d["daily_rvol"] = d["volume"] / d["baseline_volume"].replace(0, np.nan)
    d["pullback_pct"] = 100 * (1 - d["close"] / d["prior_20d_high"])
    d["prior_3d_change_pct"] = 100 * (d["prev_close"] / d["prev_close_3"] - 1)
    d["trend_strength_pct"] = 100 * (d["ma20"] / d["ma20_prev5"] - 1)
    d["day_return_pct"] = 100 * (d["close"] / d["prev_close"] - 1)
    theme = d.groupby(["date", "theme"], sort=False).agg(
        activity=("turnover_proxy", "sum"), baseline=("baseline_turnover", "sum"),
        breadth=("day_return_pct", lambda s: float((s > 0).mean())),
        coverage=("baseline_turnover", lambda s: float(s.notna().mean())),
        members=("ticker", "nunique")
    ).reset_index()
    universe = d.groupby("date")["turnover_proxy"].sum().rename("observed_universe_turnover")
    theme = theme.merge(universe, on="date", how="left")
    theme["observed_theme_share"] = theme["activity"] / theme["observed_universe_turnover"].replace(0, np.nan)
    theme["relative_activity"] = theme["activity"] / theme["baseline"].replace(0, np.nan)
    # Explicitly non-probabilistic, relative only to imported symbols.
    theme["theme_score"] = (
        40 * (theme["relative_activity"] / 3).clip(0, 1) +
        35 * theme["breadth"] +
        25 * (theme["observed_theme_share"] / .35).clip(0, 1)
    )
    d = d.merge(theme[["date", "theme", "theme_score", "coverage", "members", "relative_activity"]],
                on=["date", "theme"], how="left")
    return d.sort_values(["date", "ticker"]).reset_index(drop=True)

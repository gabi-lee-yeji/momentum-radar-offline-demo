"""Conservative daily-data audit; REVIEW never means safe for execution."""
from __future__ import annotations
import pandas as pd


def daily_quality_report(bars: pd.DataFrame) -> pd.DataFrame:
    dates = sorted(bars["date"].unique())
    rows = []
    for ticker, d in bars.groupby("ticker"):
        d = d.sort_values("date")
        observed = set(d["date"])
        interior = [day for day in dates if d.iloc[0]["date"] < day < d.iloc[-1]["date"]]
        absent = [day for day in interior if day not in observed]
        pct = d["close"].pct_change().abs() * 100
        max_jump = float(pct.max()) if pct.notna().any() else 0.0
        flags = []
        if absent:
            flags.append("MISSING_INTERIOR_SESSION_OR_SUSPENSION")
        if max_jump >= 28:
            flags.append("LARGE_PRICE_JUMP_CORPORATE_ACTION_REVIEW")
        if (d["volume"] == 0).any():
            flags.append("ZERO_VOLUME_SESSION")
        if len(d) < 30:
            flags.append("INSUFFICIENT_30_SESSION_BASELINE")
        rows.append({"ticker": ticker, "first": str(d["date"].min()), "last": str(d["date"].max()),
                     "rows": len(d), "absent_internal_dates": len(absent),
                     "max_abs_close_jump_pct": round(max_jump, 3),
                     "status": "REVIEW" if flags else "PRELIMINARY_OK",
                     "flags": ";".join(flags)})
    return pd.DataFrame(rows).sort_values(["status", "ticker"]).reset_index(drop=True)

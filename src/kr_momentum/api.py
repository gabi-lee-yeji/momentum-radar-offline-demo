"""Local-only synthetic data dashboard API; no external connections."""
from functools import lru_cache
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query

app = FastAPI(title="Momentum Radar — Offline CSV Report Demo", version="1.0.0")


@app.get("/health")
def health():
    return {"status": "ok", "mode": "research", "execution_enabled": False}


def _records(df):
    import json
    import pandas as pd
    copy = df.copy()
    for col in copy.columns:
        if isinstance(copy[col].dtype, pd.DatetimeTZDtype):
            copy[col] = copy[col].map(lambda value: value.isoformat() if pd.notna(value) else None)
    return json.loads(copy.to_json(orient="records"))


@lru_cache(maxsize=1)
def _swing_data():
    """Local completed EOD history only; never queries trade APIs."""
    from .daily import read_daily, build_daily_features
    from .swing import score_swing
    path = Path("data/sample_daily.csv")
    if not Path(path).exists():
        raise HTTPException(status_code=503, detail=f"Missing EOD prices: {path}; run kr-momentum demo-swing")
    return score_swing(build_daily_features(read_daily(path)))


@app.get("/eod/watchlist")
def eod_watchlist(as_of: str, limit: int = Query(10, ge=1, le=100)):
    from .swing import rank_swing
    try:
        return rank_swing(_swing_data(), as_of=as_of, limit=limit)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/eod/comparison")
def eod_comparison(start_date: str | None = None):
    from .swing import simulate_swing
    try:
        result = simulate_swing(_swing_data(), start_date=start_date)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"strategy": "swing_pullback", "metrics": result["metrics"],
            "data": "completed_daily_ohlcv", "trades": _records(result["trades"]),
            "note": "Research-only; not verified out-of-sample results or a live price stream"}


@app.get("/dashboard", include_in_schema=False)
def dashboard():
    """Local prototype UI; server binds to 127.0.0.1 in README."""
    from fastapi.responses import HTMLResponse
    return HTMLResponse((Path(__file__).parent / "dashboard.html").read_text(encoding="utf-8"))


@app.get("/eod/meta")
def eod_meta():
    df = _swing_data()
    latest = max(df["date"])
    return {"mode": "RESEARCH_ONLY", "data_source": "SYNTHETIC_DEMO",
            "latest_session": str(latest), "available_after": f"{latest}T16:10:00+09:00",
            "symbols_observed": int(df[df["date"] == latest]["ticker"].nunique()),
            "trading_enabled": False,
            "warning": "Fictional sample; not a real-time quote or investment advice"}


@app.get("/eod/themes")
def eod_themes(date: str | None = None):
    df = _swing_data()
    selected_date = date or str(max(df["date"]))
    subset = df[df["date"].astype(str) == selected_date]
    if subset.empty:
        return {"data": [], "scope": "Imported stock universe only"}
    summary = subset.groupby("theme", as_index=False).agg(
        theme_score=("theme_score", "max"), relative_activity=("relative_activity", "max"),
        observed_members=("ticker", "nunique"), signal_count=("swing_signal", "sum"))
    return {"data": _records(summary.sort_values("theme_score", ascending=False)),
            "date": selected_date, "scope": "Imported stock universe only, not actual market-wide fund flow"}


@app.get("/eod/quality")
def eod_quality():
    from .daily_quality import daily_quality_report
    return {"data": _records(daily_quality_report(_swing_data())),
            "note": "PRELIMINARY_OK is not independently verified provider completeness or corporate action clearance"}

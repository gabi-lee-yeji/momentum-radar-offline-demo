"""Deterministic, explicitly fictitious daily OHLCV sample."""
from pathlib import Path
import numpy as np
import pandas as pd

TICKERS = [
    ("100001", "반도체", 20000.0), ("100002", "반도체", 15000.0),
    ("100003", "로봇", 12000.0), ("100004", "로봇", 27000.0),
    ("100005", "바이오", 32000.0), ("100006", "바이오", 9800.0),
]


def make_daily_sample(seed: int = 321, days: int = 98) -> pd.DataFrame:
    """Generate fictional daily OHLCV; never loads external prices."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2026-06-08", periods=days)
    output = []
    for ti, (ticker, theme, price) in enumerate(TICKERS):
        previous_close = float(price)
        for i, day in enumerate(dates):
            # Repeating fictional cycle: multi-day dip then partial bullish reversal.
            phase = i % 17
            drift = 0.0037 + rng.normal(0, 0.0020)
            if phase in (9, 10, 11):
                drift -= 0.016 + 0.002 * (ti % 2)
            elif phase == 12:
                drift += 0.017 + 0.001 * (ti % 3)
            op = previous_close * (1 + rng.normal(0, 0.001))
            close = previous_close * (1 + drift)
            high = max(op, close) * (1 + rng.uniform(0.002, 0.006))
            low = min(op, close) * (1 - rng.uniform(0.002, 0.006))
            volume = max(1000, int((60_000 + 10_000 * (ti % 2)) * rng.uniform(.75, 1.25)))
            output.append({"date": day.date().isoformat(), "ticker": ticker,
                "theme": theme, "open": round(op, 2), "high": round(high, 2),
                "low": round(low, 2), "close": round(close, 2), "volume": volume})
            previous_close = close
    return pd.DataFrame(output)


def write_daily_sample(directory: str | Path) -> Path:
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "sample_daily.csv"
    make_daily_sample().to_csv(target, index=False)
    return target

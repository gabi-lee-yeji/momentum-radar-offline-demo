"""Metrics for the synthetic simulation."""
import pandas as pd


def metrics(trades: pd.DataFrame, equity: pd.DataFrame, initial_cash: float):
    count = len(trades)
    pnl = trades["pnl_krw"] if count else pd.Series(dtype="float64")
    wins = float(pnl[pnl > 0].sum()) if count else 0.0
    losses = float(-pnl[pnl < 0].sum()) if count else 0.0
    if not equity.empty:
        curve = pd.concat([pd.Series([initial_cash]), equity["equity_krw"]], ignore_index=True)
        drawdown = curve / curve.cummax() - 1
        max_dd = float(drawdown.min() * 100)
        final_equity = float(equity.iloc[-1]["equity_krw"])
    else:
        max_dd, final_equity = 0.0, float(initial_cash)
    return {
        "trades": count,
        "win_rate_pct": round(100 * (pnl > 0).mean(), 3) if count else None,
        "avg_net_trade_return_pct": round(float(trades["net_return_pct"].mean()), 4) if count else None,
        "profit_factor": round(wins / losses, 4) if losses else None,  # undefined without losing trades
        "net_profit_krw": round(final_equity - initial_cash, 2),
        "return_on_initial_cash_pct": round(100 * (final_equity / initial_cash - 1), 4),
        "max_drawdown_pct": round(max_dd, 4),
    }

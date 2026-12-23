"""Offline CSV report commands."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Offline CSV reporting demo; no network or orders")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sd = sub.add_parser("demo-swing", help="Synthetic EOD pullback demo (fictional data)")
    sd.add_argument("--data-dir", default="data")
    sd.add_argument("--output", default="reports_swing")
    sb = sub.add_parser("backtest-swing", help="Evaluate a locally supplied daily CSV")
    sb.add_argument("--bars", required=True)
    sb.add_argument("--start-date", required=True)
    sb.add_argument("--output", default="reports_swing")
    sw = sub.add_parser("watchlist-swing", help="EOD watchlist, after 16:10 KST only")
    sw.add_argument("--bars", required=True)
    sw.add_argument("--as-of", required=True, help="Explicit time zone, e.g. 2026-11-06T16:20:00+09:00")
    sw.add_argument("--output", default="reports_swing/watchlist.json")
    aq = sub.add_parser("audit-daily", help="Flag missing daily sessions and large price jumps")
    aq.add_argument("--bars", required=True)
    aq.add_argument("--output", default="reports_swing/quality.csv")
    args = parser.parse_args()
    if args.cmd == "audit-daily":
        from .daily import read_daily
        from .daily_quality import daily_quality_report
        result = daily_quality_report(read_daily(args.bars))
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(target, index=False)
        print(json.dumps({"rows": len(result), "status": result.status.value_counts().to_dict(),
                          "file": str(target)}, ensure_ascii=False, indent=2))
        return
    if args.cmd in {"demo-swing", "backtest-swing", "watchlist-swing"}:
        from .daily import read_daily, build_daily_features
        from .swing import score_swing, simulate_swing, rank_swing
        from .synthetic import write_daily_sample
        path = write_daily_sample(args.data_dir) if args.cmd == "demo-swing" else args.bars
        source = score_swing(build_daily_features(read_daily(path)))
        if args.cmd == "watchlist-swing":
            result = rank_swing(source, as_of=args.as_of)
            target = Path(args.output)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
            return
        days = sorted(source["date"].unique())
        start_date = str(days[-30]) if args.cmd == "demo-swing" else args.start_date
        backtest = simulate_swing(source, start_date=start_date)
        out = Path(args.output)
        out.mkdir(parents=True, exist_ok=True)
        backtest["trades"].to_csv(out / "trades_swing_pullback.csv", index=False)
        backtest["equity"].to_csv(out / "equity_swing_pullback.csv", index=False)
        signals = source[source["swing_signal"]]
        signals[["date", "ticker", "theme", "close", "swing_score", "daily_rvol", "pullback_pct"]].to_csv(
            out / "signals_swing_pullback.csv", index=False)
        result = {"swing_pullback": backtest["metrics"],
                  "scope": {"source": "synthetic_independent_eod_tape" if args.cmd == "demo-swing" else "user_daily_csv",
                            "evaluation_start": start_date, "bar_unit": "1d", "entry": "next_session_open",
                            "note": "Illustrative costs, NO real-world profitability evidence; corporate-action filter required"}}
        (out / "comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        print(f"Report: {out}")
        return

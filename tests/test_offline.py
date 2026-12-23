"""Offline tests discoverable by both pytest and unittest."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
from fastapi.testclient import TestClient
from kr_momentum.daily import normalize_daily, build_daily_features, read_daily
from kr_momentum.synthetic import make_daily_sample, write_daily_sample
from kr_momentum.daily_quality import daily_quality_report
from kr_momentum.swing import score_swing, simulate_swing, rank_swing, _exit, SwingExecutionConfig

ROOT = Path(__file__).resolve().parents[1]


def eod():
    return score_swing(build_daily_features(normalize_daily(make_daily_sample())))


class OfflineDemoTest(unittest.TestCase):
    def test_fixture_is_deterministic_and_fictional(self):
        sample = make_daily_sample()
        self.assertEqual(len(sample), 588)
        self.assertEqual(sample.ticker.nunique(), 6)
        pd.testing.assert_frame_equal(normalize_daily(sample), read_daily(ROOT / "data/sample_daily.csv"))

    def test_invalid_and_duplicate_ohlc(self):
        sample = make_daily_sample(days=2)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            normalize_daily(pd.concat([sample, sample.iloc[:1]]))
        sample.loc[0, "high"] = 1
        with self.assertRaisesRegex(ValueError, "Invalid daily OHLC"):
            normalize_daily(sample)

    def test_future_data_does_not_change_past_signal(self):
        base = normalize_daily(make_daily_sample())
        cutoff = sorted(base.date.unique())[50]
        original = score_swing(build_daily_features(base))
        changed = base.copy()
        changed.loc[changed.date > cutoff, "volume"] *= 1000
        again = score_swing(build_daily_features(changed))
        for ticker in base.ticker.unique():
            old = original[(original.ticker == ticker) & (original.date == cutoff)].iloc[0]
            new = again[(again.ticker == ticker) & (again.date == cutoff)].iloc[0]
            self.assertEqual(bool(old.swing_signal), bool(new.swing_signal))
            self.assertAlmostEqual(old.daily_rvol, new.daily_rvol)

    def test_simulation_enters_next_session(self):
        source = eod()
        result = simulate_swing(source, start_date=str(sorted(source.date.unique())[-30]))
        self.assertGreater(len(result["trades"]), 0)
        for row in result["trades"].itertuples():
            dates = list(source[source.ticker == row.ticker].date)
            self.assertEqual(dates.index(row.entry_date), dates.index(row.signal_date) + 1)

    def test_stop_first_and_hold_open_precedence(self):
        cfg = SwingExecutionConfig()
        pos = {"entry_price": 100., "entry_idx": 0}
        bar = SimpleNamespace(open=100., low=90., high=120.)
        self.assertEqual(_exit(pos, bar, cfg, 1), ("stop", 96.5))
        self.assertEqual(_exit(pos, bar, cfg, cfg.max_hold_sessions), ("hold_limit_open", 100.))
        self.assertEqual(_exit(pos, SimpleNamespace(open=90., low=80., high=130.), cfg, 1), ("stop_gap", 90.))

    def test_after_close_gate(self):
        source = eod()
        last = max(source.date)
        early = rank_swing(source, as_of=f"{last}T15:40:00+09:00")
        late = rank_swing(source, as_of=f"{last}T16:20:00+09:00")
        self.assertNotEqual(early["signal_date"], str(last))
        self.assertEqual(late["signal_date"], str(last))
        self.assertEqual(late["count"], 5)

    def test_stale_input_returns_no_candidates(self):
        source = eod()
        day = max(source.date) + timedelta(days=15)
        result = rank_swing(source, as_of=f"{day}T16:20:00+09:00")
        self.assertEqual(result["data_status"], "STALE_HISTORY")
        self.assertEqual(result["count"], 0)

    def test_missing_date_and_price_jump_flags(self):
        raw = normalize_daily(make_daily_sample(days=35))
        ticker = raw.ticker.iloc[0]
        dates = sorted(raw.date.unique())
        raw = raw[~((raw.ticker == ticker) & (raw.date == dates[10]))].copy()
        mask = (raw.ticker == ticker) & (raw.date == dates[21])
        raw.loc[mask, "close"] *= 1.30
        raw.loc[mask, "high"] = raw.loc[mask, ["open", "close"]].max(axis=1) * 1.01
        row = daily_quality_report(raw).loc[lambda df: df.ticker == ticker].iloc[0]
        self.assertEqual(row.status, "REVIEW")
        self.assertEqual(row.absent_internal_dates, 1)
        self.assertIn("LARGE_PRICE_JUMP", row["flags"])

    def test_cli_generates_reports_matching_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
            def run(*args):
                return subprocess.run([sys.executable, "-m", "kr_momentum", *args],
                                      cwd=folder, env=env, check=True, capture_output=True, text=True)
            run("demo-swing")
            run("audit-daily", "--bars", "data/sample_daily.csv", "--output", "reports_swing/quality.csv")
            run("watchlist-swing", "--bars", "data/sample_daily.csv", "--as-of",
                "2026-10-21T16:20:00+09:00", "--output", "reports_swing/watchlist.json")
            self.assertEqual((folder / "reports_swing/quality.csv").read_text(),
                             (ROOT / "demo-output/quality.csv").read_text())
            self.assertEqual(json.loads((folder / "reports_swing/watchlist.json").read_text())["count"], 5)
            self.assertTrue((folder / "reports_swing/comparison.json").is_file())

    def test_http_routes_and_read_only_contract(self):
        from kr_momentum.api import app, _swing_data
        _swing_data.cache_clear()
        try:
            with TestClient(app) as client:
                routes = ["/health", "/dashboard", "/docs", "/eod/meta", "/eod/themes",
                          "/eod/comparison", "/eod/quality",
                          "/eod/watchlist?as_of=2026-10-21T16:20:00%2B09:00"]
                for route in routes:
                    with self.subTest(route=route):
                        self.assertEqual(client.get(route).status_code, 200)
                self.assertFalse(client.get("/health").json()["execution_enabled"])
                self.assertEqual(client.get("/eod/meta").json()["data_source"], "SYNTHETIC_DEMO")
                self.assertEqual(client.get("/eod/watchlist", params={"as_of": "2026-10-21T16:20:00+09:00"}).json()["count"], 5)
                self.assertIn("Momentum Radar", client.get("/dashboard").text)
                paths = client.get("/openapi.json").json()["paths"]
                self.assertEqual(set(paths), {"/health", "/eod/watchlist", "/eod/comparison",
                                              "/eod/meta", "/eod/themes", "/eod/quality"})
                self.assertTrue(all(set(methods) == {"get"} for methods in paths.values()))
        finally:
            _swing_data.cache_clear()


if __name__ == "__main__":
    unittest.main()

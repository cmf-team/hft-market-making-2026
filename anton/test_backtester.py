import unittest

import pandas as pd

from engine import BacktestEngine
from strategy import AvellanedaStoikovStrategy


class TestBacktester(unittest.TestCase):
    def _toy_lob(self):
        return pd.DataFrame(
            [
                {
                    "local_timestamp": 1,
                    "bids[0].price": 100.0,
                    "bids[0].amount": 10.0,
                    "asks[0].price": 100.1,
                    "asks[0].amount": 10.0,
                    "mid_price": 100.05,
                    "microprice": 100.05,
                },
                {
                    "local_timestamp": 2,
                    "bids[0].price": 100.0,
                    "bids[0].amount": 10.0,
                    "asks[0].price": 100.1,
                    "asks[0].amount": 10.0,
                    "mid_price": 100.05,
                    "microprice": 100.05,
                },
            ]
        )

    def _toy_trades(self):
        return pd.DataFrame(
            [
                {"local_timestamp": 1, "side": "sell", "price": 99.9, "amount": 5.0},
                {"local_timestamp": 2, "side": "buy", "price": 100.2, "amount": 5.0},
            ]
        )

    def test_strategy_quotes_have_positive_spread(self):
        s = AvellanedaStoikovStrategy(gamma=0.01, sigma=0.001, k=1000.0)
        bid, ask, _ = s.quote(mid_price=100.0, inventory=0.0, t=0)
        self.assertLess(bid, ask)

    def test_engine_produces_equity_curve(self):
        s = AvellanedaStoikovStrategy(
            gamma=0.01,
            sigma=0.001,
            k=1000000.0,
            order_size=1.0,
        )
        e = BacktestEngine(
            lob_data=self._toy_lob(),
            trades_data=self._toy_trades(),
            strategy=s,
            queue_fill_ratio=1.0,
        )
        out = e.run(steps=1)
        self.assertIn("equity_curve", out)
        self.assertEqual(len(out["equity_curve"]), 1)


if __name__ == "__main__":
    unittest.main()

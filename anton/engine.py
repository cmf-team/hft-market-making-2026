class BacktestEngine:
    """Event replay on LOB rows with optional tape fills between snapshots."""

    def __init__(
        self,
        lob_data,
        trades_data,
        strategy,
        maker_fee_bps=0.0,
        taker_fee_bps=0.0,
        latency_steps=0,
        queue_fill_ratio=0.5,
    ):
        self.lob_data = lob_data
        self.trades_data = trades_data
        self.strategy = strategy
        self.maker_fee_rate = maker_fee_bps / 10000.0
        self.taker_fee_rate = taker_fee_bps / 10000.0
        self.latency_steps = max(0, int(latency_steps))
        self.queue_fill_ratio = max(0.0, min(1.0, queue_fill_ratio))

        self.inventory = 0.0
        self.cash = 0.0
        self.turnover = 0.0
        self.fills = 0
        # scan pointer into trades tape assumed monotonic in time with LOB
        self.trades_idx = 0

        self.bid_order = None
        self.ask_order = None
        self.equity_curve = []

    def _trade_slice(self, start_ts, end_ts):
        """Trades with timestamp in (start_ts, end_ts] for incremental scan."""
        trades = self.trades_data
        start = self.trades_idx
        n = len(trades)
        while start < n and trades.iloc[start]["local_timestamp"] < start_ts:
            start += 1
        end = start
        while end < n and trades.iloc[end]["local_timestamp"] <= end_ts:
            end += 1
        # next call continues from here so we never rescan old tape
        self.trades_idx = start
        return trades.iloc[start:end]

    def _fill_buy(self, qty, price, is_taker=False):
        fee_rate = self.taker_fee_rate if is_taker else self.maker_fee_rate
        gross = qty * price
        fee = gross * fee_rate
        self.inventory += qty
        self.cash -= gross + fee
        self.turnover += gross
        self.fills += 1

    def _fill_sell(self, qty, price, is_taker=False):
        fee_rate = self.taker_fee_rate if is_taker else self.maker_fee_rate
        gross = qty * price
        fee = gross * fee_rate
        self.inventory -= qty
        self.cash += gross - fee
        self.turnover += gross
        self.fills += 1

    def run(self, steps=2000, start_index=0):
        # need i+1 for tape window so cap at len-1
        max_rows = len(self.lob_data) - 1
        start = max(0, min(start_index, max_rows - 1))
        rows = min(steps, max_rows - start)
        for rel_i in range(rows):
            i = start + rel_i
            row = self.lob_data.iloc[i]
            nxt = self.lob_data.iloc[i + 1]

            bid_liq = row["bids[0].amount"]
            ask_liq = row["asks[0].amount"]
            mid = row["mid_price"]

            bid_px, ask_px, size = self.strategy.quote(
                mid_price=mid,
                inventory=self.inventory,
                t=i,
                context={"microprice": row["microprice"]},
            )
            # fresh cancel replace each row no carry over of queue time
            self.bid_order = {"price": bid_px, "remaining": size}
            self.ask_order = {"price": ask_px, "remaining": size}

            # crosses use delayed LOB snapshot to model quote latency in steps
            delayed_i = min(i + self.latency_steps, len(self.lob_data) - 1)
            delayed_row = self.lob_data.iloc[delayed_i]
            delayed_bid = delayed_row["bids[0].price"]
            delayed_ask = delayed_row["asks[0].price"]

            # buy fill if best ask trades through our bid price on delayed book
            if delayed_ask <= self.bid_order["price"]:
                # cap by L1 size at quote time not delayed book a simple choice
                fill_qty = min(
                    self.bid_order["remaining"],
                    max(0.0, ask_liq) * self.queue_fill_ratio,
                )
                if fill_qty > 0:
                    self._fill_buy(fill_qty, self.bid_order["price"], is_taker=False)
                    self.bid_order["remaining"] -= fill_qty

            # sell fill if best bid trades through our ask price on delayed book
            if delayed_bid >= self.ask_order["price"]:
                fill_qty = min(
                    self.ask_order["remaining"],
                    max(0.0, bid_liq) * self.queue_fill_ratio,
                )
                if fill_qty > 0:
                    self._fill_sell(fill_qty, self.ask_order["price"], is_taker=False)
                    self.ask_order["remaining"] -= fill_qty

            tape = self._trade_slice(row["local_timestamp"], nxt["local_timestamp"])
            for _, tr in tape.iterrows():
                # aggressive sell in tape can lift liquidity at our bid
                if self.bid_order["remaining"] > 0 and tr["side"] == "sell" and tr["price"] <= self.bid_order["price"]:
                    qty = min(self.bid_order["remaining"], tr["amount"] * self.queue_fill_ratio)
                    self._fill_buy(qty, self.bid_order["price"], is_taker=False)
                    self.bid_order["remaining"] -= qty
                # aggressive buy in tape can lift liquidity at our ask
                if self.ask_order["remaining"] > 0 and tr["side"] == "buy" and tr["price"] >= self.ask_order["price"]:
                    qty = min(self.ask_order["remaining"], tr["amount"] * self.queue_fill_ratio)
                    self._fill_sell(qty, self.ask_order["price"], is_taker=False)
                    self.ask_order["remaining"] -= qty

            # mark to market at snapshot mid not delayed mid
            equity = self.cash + self.inventory * mid
            self.equity_curve.append(equity)

        # PnL in metrics uses last mid inside the simulated range
        final_mid = self.lob_data.iloc[start + rows]["mid_price"]
        return {
            "cash": self.cash,
            "inventory": self.inventory,
            "turnover": self.turnover,
            "fills": self.fills,
            "final_mid": final_mid,
            "equity_curve": self.equity_curve,
        }

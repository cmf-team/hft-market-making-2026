from dataloader import DataFeed
from order_book import OrderBook
from portfolio import Portfolio

# main Backtest class.
class Backtester:

    # constructor.
    def __init__(
        self,
        feed: DataFeed,
        order_book: OrderBook,
        portfolio: Portfolio,
        strategy
    ):
        self._feed = feed
        self._order_book = order_book
        self._portfolio = portfolio
        self._strategy = strategy
        self._pnl_history = []  # добавить
        self._last_snapshot = None  # для последней цены

    # main loop.
    def run(self):
        lob_count = 0

        for event in self._feed:

            # 1.0. if it is lob event.
            if event.event_type == "lob":
                snapshot = event.lob
                self._last_snapshot = snapshot

                # 1.1 Execute all active orders based on current snapshot.
                fills = self._order_book.match_orders(snapshot)

                # 1.2. Update portfolio based on every fill.
                for fill in fills:
                    self._portfolio.process_fill(fill)

                # 1.3. If we have strategy - make decision.
                if self._strategy is not None:
                    self._order_book.cancel_all()
                    orders = self._strategy.on_lob(snapshot, self._portfolio)

                    for side, price, quantity in orders:
                        self._order_book.place_order(
                            side=side,
                            price=price,
                            quantity=quantity,
                            timestamp=snapshot.timestamp,
                        )

                # 1.4. Log PnL.
                lob_count += 1

                if lob_count % 100 == 0:
                    pnl = self._portfolio.pnl(snapshot.mid_price)
                    self._pnl_history.append((snapshot.timestamp, pnl))

                    
    def final_report(self):
        if self._last_snapshot:
            final_pnl = self._portfolio.pnl(self._last_snapshot.mid_price)
            print(f"\n{'='*40}")
            print(f"BACKTEST FINAL REPORT")
            print(f"{'='*40}")
            print(f"Final PnL       : {final_pnl:.6f}")
            print(f"Final inventory : {self._portfolio._inventory:.0f}")
            print(f"Final cash      : {self._portfolio._cash:.2f}")
            print(f"Total turnover  : {self._portfolio._turnover:.2f}")
            print(f"Number of fills : {self._portfolio._n_fills}")
            print(f"{'='*40}")
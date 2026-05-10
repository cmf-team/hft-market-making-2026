import numpy as np
from typing import List
from numpy.typing import NDArray
from numba import njit
from numba.types import int64, float64, Tuple
from numba.typed import List

default_fee = 0.0

tick_type = Tuple((int64, int64, float64, int64))  # index field added
trade_type = Tuple((int64, int64, float64, float64, int64, int64, float64, float64, int64))  # TPairTrade

# Tick trade record structure
TTick = np.dtype([
    ('DateTime', 'M8[us]'),
    ('Price', float),
    ('Size', float)
])

TBidAsk = np.dtype([
    ('DateTime', np.int64),
    ('BidPrice', float), 
    ('AskPrice', float)
], metadata={'name': 'TBidAsk'})

# Paired trade record structure
TPairTrade = np.dtype([
    ('X0', np.int64), ('T0', 'M8[us]'), ('Price0', float), ('MidPrice0', float),
    ('X1', np.int64), ('T1', 'M8[us]'), ('Price1', float), ('MidPrice1', float),
    ('Size', float)
])

# Profit record structure
TProfit = np.dtype([
    ('Index', np.int64),
    ('DateTime', 'M8[us]'),
    ('RawPnL', float),
    ('MidPnL', float),
    ('Fee', float),
    ('Profit', float)
], metadata={'name': 'TProfit'})


def npTrades(trades: List) -> NDArray[TPairTrade]:
    """Converts trades from backtestXX func result to the numpy structured array"""

    return np.array(trades, dtype=TPairTrade).view(np.recarray)


@njit(nogil=True)
def npEquity(Deals: NDArray[TTick], Spread: NDArray[TBidAsk] = None, fee=default_fee) -> NDArray[np.float32]:
    if Spread is not None:
        Eq = np.zeros(len(Spread))
        k = money = pos = 0
        for i in range(len(Spread)):
            while k < len(Deals) and Deals[k].DateTime <= Spread[i].DateTime:
                pos += Deals[k].Size
                t = Deals[k].Size * Deals[k].Price
                money -= t + abs(t) * fee/100
                k += 1
            Eq[i] = money + pos * (Spread[i].BidPrice + Spread[i].AskPrice) / 2

    # trades-only equity line
    else:
        Eq = np.cumsum(Deals.Size) * Deals.Price - np.cumsum(Deals.Size * Deals.Price)
        Fee = np.cumsum(np.abs(Deals.Size) * Deals.Price * fee/100)
        Eq -= Fee

    return Eq

@njit(nogil=True)
def getPair(Deals: NDArray[TTick]) -> NDArray[TPairTrade]:
    """Converts deals to paired trades"""
    positions = List.empty_list(tick_type)
    trades = List.empty_list(trade_type)
    ts = Deals.DateTime.view(int64)

    for i, d in enumerate(Deals):
        price, size = d[1], d[2]
        if len(positions) == 0 or np.sign(positions[-1][-1]) == np.sign(size):
            positions.append((i, ts[i], price, size))  # Index, DateTime, Price, Size
        else:
            # match current opposite deal with open position(s)
            remain = size
            while remain != 0 and len(positions) > 0:
                c = positions.pop()
                trades.append((c[0], c[1], c[2], c[2], i, ts[i], price, price, c[3]))
                remain += c[3]
            if remain != 0:
                positions.append((i, ts[i], price, remain))
    return trades

def getProfit(trades: NDArray[TPairTrade], fee_percent=default_fee, inversed: bool = False) -> NDArray[TProfit]:
    """Returns profit values for trades"""

    P = np.zeros(len(trades), dtype=TProfit).view(np.recarray)
    if inversed:
        P.RawPnL = (1/trades.Price0 - 1/trades.Price1) * trades.Size * 1000
        P.MidPnL = (1/trades.MidPrice0 - 1/trades.MidPrice1) * trades.Size * 1000
        P.Fee = fee_percent/100 * abs(trades.Size) * (1/trades.Price1 + 1/trades.Price0) * 1000
    else:
        P.RawPnL = (trades.Price1 - trades.Price0) * trades.Size
        P.MidPnL = (trades.MidPrice1 - trades.MidPrice0) * trades.Size
        P.Fee = fee_percent/100 * (trades.Price1 + trades.Price0) * abs(trades.Size)

    P.Profit = P.RawPnL - P.Fee
    P.Index = trades.X1
    P.DateTime = trades.T1.astype('M8[us]')

    return P
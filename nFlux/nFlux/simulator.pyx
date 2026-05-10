# cython: language_level=3
# cython: boundscheck=False
# cython: cdivision=True
# cython: nonecheck=False
# cython: initializedcheck=False

import numpy as np
from numpy.typing import NDArray
from json import dumps
from tqdm.auto import tqdm
from os.path import abspath
from hashlib import md5
from getpass import getuser
import posix_ipc
from multiprocessing.shared_memory import SharedMemory
from typing import get_type_hints

from .utils import iterable, shmExists, flatList
from .histarc import npSnap, getStepPrice
from .backtest import npEquity, getPair, npTrades, getProfit

from numpy cimport dtype
from libc.stdint cimport uint8_t, uint16_t, int64_t
from libc.math cimport round, ceil, floor
from libc.string cimport memcpy
from libcpp.vector cimport vector
from posix.time cimport clock_gettime, CLOCK_REALTIME, timespec
from cython.operator cimport dereference as deref
from .simulator cimport COrderlog, COrderPair, CBookMetric, CBidAsk


# Orderbook values structure
TBookMetric = np.dtype([
    ('DateTime', 'i8'),
    ('Level', 'u2'),
    ('BidPrice', 'f8'),
    ('AskPrice', 'f8'),
    ('BidSize', 'f8'),
    ('AskSize', 'f8'),
], metadata={'name': 'TBookMetric'})

TBidAsk = np.dtype([
    ('DateTime', np.int64),
    ('BidPrice', float), 
    ('AskPrice', float)
], metadata={'name': 'TBidAsk'})

# Orderlog numpy dtype structure definition (must be byte-identical with the COrderlog)
TOrderlog = np.dtype([
    ('DateTime', np.int64),
    ('OrderID', np.int64),
    ('Price', np.double),
    ('Size', np.uint32),
    ('Action', np.int8),
    ('Side', 'S1'),
    ('DealID', np.int64),
    ('DealPrice', np.double)
], metadata={'name': 'TOrderlog'})

TDeal = np.dtype([
    ('DateTime', 'M8[us]'),
    ('Price', np.float64),
    ('Size', np.int32),
    ('Fee', np.float64),
    ('DealID', np.int32),
    ('OrderID', np.int64)
])

TPairTrade = np.dtype([
    ('X0', np.int64), ('T0', 'M8[us]'), ('Price0', float), ('MidPrice0', float),
    ('X1', np.int64), ('T1', 'M8[us]'), ('Price1', float), ('MidPrice1', float),
    ('Size', float)
])


cdef public double roundstep(const double value, const double step):
    """round to specified step value"""
    return round(value / step) * step

cdef double _round(float x, int decimals=6):
    """np.round pure cython analog"""
    cdef double multiplier = 10 ** decimals
    return round(x * multiplier) / multiplier

cdef public double floorstep(const double value, const double step):
    """round down to specified step value"""
    return floor(value / step) * step

cdef public double ceilstep(const double value, const double step):
    """round up to the specified step value"""
    return ceil(value / step) * step


def getOffset(dtype, field_name):
    """Return byte offset of `field_name` in `dtype`, handling subarrays and nested records."""

    # 1) If this is a subarray dtype, unwrap to its base record dtype
    if dtype.subdtype:
        base_dt, _ = dtype.subdtype
        return getOffset(base_dt, field_name)

    # 2) If there are no fields here, we can’t find the name
    if not dtype.fields:
        raise KeyError(f"Field {field_name!r} not found in dtype {dtype}")

    # 3) Direct hit at this level
    if field_name in dtype.fields:
        return dtype.fields[field_name][1]

    # 4) Otherwise, recurse into each field’s dtype
    for name, (sub, outer_offset) in dtype.fields.items():
        # unwrap a nested subarray if present
        base_dt = sub.subdtype[0] if sub.subdtype else sub
        try:
            return outer_offset + getOffset(base_dt, field_name)
        except KeyError:
            continue

    # 5) Not found anywhere
    raise KeyError(f"Field {field_name!r} not found in dtype {dtype}")


cdef class TBaseFeature:
    """Base feature class. Numpy structures arrays is used as inputs and outputs"""
    def __init__(self, field_name: str = None):
        self.source = None
        self.in_dtype = None
        self.out_dtype = None
        self.input_ptr = NULL
        self.ready = True
        self.field_name = field_name
        self.name = self.__repr__()
        self.update_count = 0
        self.ready_count = 0
        self.eof = False
        self.wait_ready = True

    def __repr__(self):
        return f'{self.__class__.__name__[1:].replace("Feature", "")}' # use TxxxFeature mask

    def set_input(self, TBaseFeature source):
        """Can use any specified field in the structure as input"""

        cdef:
            uint8_t[::1] source_view = source.output.view(np.uint8)
            int offset = 0

        self.source = source
        if self.field_name:
            if self.field_name in source.out_dtype.fields:
                field_dtype = source.out_dtype.fields[self.field_name][0]
            else:
                # extract dtype for specified field_name
                dtype = list(source.out_dtype.fields.values())[0][0]
                if dtype.fields:
                    # using .fields for record-dtype
                    field_dtype = dtype.fields[self.field_name][0]
                else:
                    # using .subtype for subarray-dtype
                    field_dtype = dtype.subdtype[0][self.field_name]

            if self.in_dtype is field_dtype:
                offset = getOffset(dtype, self.field_name)
                self.input_ptr = &source_view[0] + offset   # points to the specified field inside source output struct
            else:
                print(f'Incompatible field types: {self.field_name} is {field_dtype} but {self.__class__.__name__} requires {self.in_dtype}')
                print('Should specify the "field_name" parameter if need to calculate one-field feature from structure')

        else:
            self.in_dtype = source.out_dtype
            self.input_ptr = &source_view[0]

    def asJSON(self) -> str:
        """Serialize feature output as JSON string"""
        Dict = {name: self.output[self.name][0][name].item() for name in self.out_dtype[self.name].names}
        return dumps(Dict)

    cdef public void update(self):
        self.ready = True

    cdef public void clear(self):
        self.update_count = 0
        self.ready_count = 0


cdef class TFeedBook(TBaseFeature):
    """L1 orderbook snapshots feed"""

    def __init__(self, arcnames: str|list, ticker: str, height: int=10, progress: bool=True):
        self.ticker = ticker
        self.arcnames = arcnames
        super().__init__()
        self.in_dtype = np.dtype([(self.name, np.byte)])
        self.height = height
        self.index = 0

        # Build shm key from full canonical paths to avoid collisions between
        # different datasets that may share similar short basenames.
        if iterable(arcnames):
            arcpaths = [abspath(arcname) for arcname in arcnames]
            self.step_price = getStepPrice(arcpaths[0], ticker)
            shm_key = '|'.join(arcpaths)
        else:
            arcpath = abspath(arcnames)
            self.step_price = getStepPrice(arcpath, ticker)
            shm_key = arcpath

        # Include schema version suffix to invalidate older shm layouts.
        shm_name = md5(f'{getuser()}_{shm_key}_{ticker}_{height}_schema_v3'.encode()).hexdigest()[:30]

        # load data on the first process call only, next calls will use the shared memory
        sem = posix_ipc.Semaphore(shm_name, flags=posix_ipc.O_CREAT, initial_value=1)
        sem.acquire()
        try:
            if shmExists(shm_name):
                # attach to the existing shared memory segment containing orderbook snapshots
                self.shm = SharedMemory(name=shm_name, create=False)
                # Record layout in shm: ts + A + vA + B + vB, all float/int64-sized fields.
                # Per snapshot: (1 + 4 * height) values, each 8 bytes.
                count = self.shm.size // ((self.height * 4 + 1) * 8)

                # create container dtype (to read all components from the single shared memory segment)
                dtype = np.dtype([
                    ('ts', 'i8', count),
                    ('A', 'f8', (self.height, count)),
                    ('vA', 'f8', (self.height, count)),
                    ('B', 'f8', (self.height, count)),
                    ('vB', 'f8', (self.height, count))
                ])
                self.data = np.ndarray(1, dtype=dtype, buffer=self.shm.buf)

            else:
                # load orderbook snapshots into shared memory for possible use by other parallel threads
                ts, A, vA, B, vB = npSnap(arcnames, ticker, height=height)
                ts = ts.astype(np.int64)

                A, vA, B, vB = A.astype('f8'), vA.astype('f8'), B.astype('f8'), vB.astype('f8')

                # npSnap may return deeper books than requested; keep exactly `height` levels
                # so shm record layout always matches attach-time shape assumptions.
                A, vA, B, vB = A[:self.height], vA[:self.height], B[:self.height], vB[:self.height]

                # create container dtype (to store all components in the single shared memory segment)
                dtype = np.dtype([
                    ('ts', ts.dtype, ts.shape),
                    ('A', A.dtype, A.shape),
                    ('vA', vA.dtype, vA.shape),
                    ('B', B.dtype, B.shape),
                    ('vB', vB.dtype, vB.shape)
                ])

                # create empty shared memory segment
                self.shm = SharedMemory(shm_name, create=True, size=dtype.itemsize)
                self.data = np.ndarray(1, dtype=dtype, buffer=self.shm.buf)

                # copy loaded data to the shared memory segment
                self.data['ts'] = ts
                self.data['A'] = A
                self.data['vA'] = vA
                self.data['B'] = B
                self.data['vB'] = vB
        finally:
            sem.release()

        sem.close()
        try:
            posix_ipc.unlink_semaphore(shm_name)
        except posix_ipc.ExistentialError:
            ...   # semaphore may already be unlinked by another process, so do nothing there to avoid error

        self.eof = self.index >= len(self.data['ts'][0]) - 1
        self.out_dtype = np.dtype([(self.name, TBookMetric, self.height)])
        self.output = np.zeros(1, dtype=self.out_dtype)
        self.output_view = self.output[0][self.name]
        self.ready = False
        self.progress = progress
        self.bar = None  # progress bar will be created later, at the first update() call
        self.prev_tm = 0

    def __repr__(self):
        return f'FeedBook({self.ticker})'


    cdef public void update(self):
        cdef:
            uint16_t h = 0
            int64_t tm
            timespec tms

        self.eof = self.index >= len(self.data['ts'][0])
        if not self.eof:
            while h < self.height:
                self.output_view[h] = CBookMetric(                  # packed struct CBookMetric:
                    self.data['ts'][0][self.index],                 #   int64_t DateTime
                    h,                                              #   uint16_t Level
                    roundstep(self.data['B'][0][h][self.index], self.step_price),   #   double BidPrice
                    roundstep(self.data['A'][0][h][self.index], self.step_price),   #   double AskPrice
                    _round(self.data['vB'][0][h][self.index]),    #   double BidSize
                    _round(self.data['vA'][0][h][self.index])     #   double AskSize
                )
                h += 1

            self.index += 1
            self.ready = True

            if self.progress and not self.bar:
                self.bar = tqdm(total=len(self.data['ts'][0]))

            # progress bar is updated every 0.1 second
            if self.progress and self.bar:
                clock_gettime(CLOCK_REALTIME, &tms)
                tm = tms.tv_sec * 10 + tms.tv_nsec // 100_000_000
                if tm > self.prev_tm:
                    self.bar.n = self.index
                    self.bar.refresh()
                    self.prev_tm = tm
        else:
            self.ready = False
            if self.progress and self.bar:
                self.bar.n = self.index
                self.bar.refresh()


    cdef public void clear(self):
        self.index = 0
        self.ready = False
        self.eof = self.index >= len(self.data['ts'][0])
        self.output[:] = 0

        # create empty progress bar
        if self.progress:
            self.bar = tqdm(total=len(self.data['ts'][0]))


cdef:
    double default_fee = 0.0                # default fee percent rate
    int64_t max_time = 86_400 * 1_000_000   # daily microseconds count


cdef class TBroker(TBaseFeature):
    """Base class for broker, that requires feed data and can execute orders"""

    def __init__(self, fee, **kwargs):
        super().__init__()
        self.oid = 0
        self.position = 0
        self.DateTime = 0
        self.step_price = 0
        self.fee = fee

    cdef public void clear(self):
        """clean internal backtester state"""
        TBaseFeature.clear(self)
        self.oid = 0
        self.position = 0
        self.DateTime = 0
        self.Orders.clear()
        self.Events.clear()
        self.Pending.clear()

    cdef public double bestBid(self):
        return 0

    cdef public double bestAsk(self):
        return 0

    cpdef public bint hasPending(self):
        """Check if there are pending orders"""
        return not self.Pending.empty()


    cpdef public int placeOrder(self, double price, int size):
        """Place new order with specified price and size (negative amount for sell order)"""
        self.oid += 1
        cdef:
            # the "-1" value means unconfirmed order event
            COrderlog state = COrderlog(self.DateTime, self.oid, price, abs(size), -1, b'B' if size > 0 else b'S', 0, 0)
            int k = self.Events.size()

        self.Pending.insert(k)      # push index of the order placement event in the pending queue
        self.Events.push_back(state)
        return self.oid


    cpdef public void cancelOrder(self, int order_id):
        """Cancel order specified by order_id"""
        cdef:
            COrderlog state
            COrderPair order
            int k

        # find the order to be cancelled by specified order_id
        for order in self.Orders:
            state = self.Events[order.first]
            if state.OrderID == order_id:
                state.DateTime = self.DateTime
                state.Action = -2
                k = self.Events.size()    # Pending will point to the new "-2" action event
                self.Pending.insert(k)
                self.Events.push_back(state)
                return

        # if not found in the Orders, check Pending
        for k in self.Pending:
            state = self.Events[k]
            if state.OrderID == order_id:
                state.DateTime = self.DateTime
                state.Action = -2
                self.Pending.insert(self.Events.size())  # Pending will point to the new "-2" action event
                self.Events.push_back(state)
                return


    cpdef public void cancelAll(self):
        """Cancel all active orders"""
        cdef:
            COrderlog state
            COrderPair order

        # iterate all active own orders and cancel it by orderID
        for order in self.Orders:
            state = self.Events[order.first]
            self.cancelOrder(state.OrderID)


    cpdef getEvents(self):
        """Returns full orderlog as numpy structured array"""
        if self.Events.size() == 0:
            return np.empty(0, dtype=TOrderlog).view(np.recarray)

        cdef:
            int count = self.Events.size()
            # Need to create typed and sized memoryview to pass it into numpy funcs
            COrderlog[::1] data_view = <COrderlog[:count]>self.Events.data()

        result = np.ndarray(shape=count, dtype=TOrderlog, buffer=data_view)
        result.setflags(write=False)  # Make array read-only to prevent internal vector's data corruption
        return result.view(np.recarray)


    def getDeals(self) -> NDArray[TDeal]:
        """
        Create single-side filled trades structured array

        Returns:
            NDArray[TDeal]: Array with fields: DateTime, Price, Size, Fee, DealID, OrderID
        """

        Events = self.getEvents()
        Deals = Events[Events.Action == 2]
        return np.rec.fromarrays([
            Deals.DateTime,
            Deals.DealPrice,
            np.where(Deals.Side == b'B', 1, -1) * Deals.Size,
            self.fee / 100 * Deals.Size * Deals.DealPrice,
            Deals.DealID,
            Deals.OrderID
        ], dtype=TDeal).view(np.recarray)


    def getEquity(self) -> NDArray[np.float64]:
        """Returns equity line (by deals only, no intraday)"""
        return npEquity(self.getDeals(), fee=self.fee)


    def getPaired(self) -> NDArray[TPairTrade]:
        return getProfit(npTrades(getPair(self.getDeals())), fee_percent=self.fee)  # create paired trades array


    def getReport(self) -> dict:
        """Returns trade metrics report"""
        Events, Deals = self.getEvents(), self.getDeals()
        Eq, Paired = self.getEquity(), self.getPaired()
        Returns = np.diff(Eq)[1:]
        #Returns = Eq[1:] / Eq[:-1]
        ret_volatility = np.std(Returns) if len(Returns) > 0 else 1

        order_count = np.count_nonzero(Events.Action == 1)
        Pos = Deals.Size.cumsum()
        limit = max(-Pos.min(), Pos.max()) if len(Pos) > 0 else 1
        if limit < 1: limit = 1
        Profit = Paired[Paired.Profit >= 0]['Profit']
        Loss = -Paired[Paired.Profit < 0]['Profit']

        if len(Deals) > 0:
            return {
                 # profit value
                'Profit': Eq[-1],
                 # percent change of equity with limit respect
                'PctProfit': (Eq[-1] / Deals[0].Price / limit * 100) if len(Eq) > 1 and len(Deals) > 0 else 0,
                 # Sharpe ratio without risk-free adjustment
                'Sharpe': (np.mean(Returns) / ret_volatility) if len(Returns) > 1 and ret_volatility != 0 else 0,
                 # number of single-side deals
                'Deals': len(Deals),
                 # number of orders
                'Orders': order_count,
                 # percentage of filled orders
                'PctFill': (len(Deals) / order_count * 100) if order_count > 0 else 0,
                 # percentage of winning trades
                'PctWin': (len(Profit) / len(Paired) * 100) if len(Paired) > 0 else 100,
                 # profit factor (can be infinite if there are no loss trades, so limit it)
                'PFactor': (Profit.sum() / Loss.sum()) if len(Profit) > 0 and len(Loss) > 0 and Loss.sum() != 0 else 100,
                 # notional value turnover
                'Turnover': np.sum(Deals.Price * np.abs(Deals.Size)),
                 # total Fee
                'Fee': Deals.Fee.sum()
            }
        else:
            return {
                'Profit': 0,
                'PctProfit': 0,
                'Sharpe': 0,
                'Deals': 0,
                'Orders': order_count,
                'PctFill': 0,
                'PctWin': 0,
                'PFactor': 0,
                'Turnover': 0,
                'Fee': 0
            }

cdef class TBacktestL2(TBroker):
    """The L2 backtester class with queue and latency respect"""

    def __init__(self, latency=5_000, fee=default_fee):
        self.DateTime = 0
        self.latency = latency
        super().__init__(fee)
        self.in_dtype = TBookMetric
        self.input_view = None     # will be linked by set_input() call
        self.name = 'BacktestL2'
        self.out_dtype = dtype([(self.name, TOrderlog)])
        self.output = np.zeros(1, dtype=self.out_dtype)
        self.output_view = self.output

    def set_input(self, source: TFeedBook):
        TBaseFeature.set_input(self, source)
        if isinstance(source, TFeedBook):
            self.step_price = source.step_price
            self.input_view = source.output_view

    cdef public double bestBid(self):
        return self.input_view[0].BidPrice

    cdef public double bestAsk(self):
        return self.input_view[0].AskPrice

    cdef public void processPendingOrders(self):
        """Activate pending orders when the 'latency' microsecond delay expired"""
        cdef:
            int i, k
            vector[int] Removed
            COrderlog state    # orderlog is a sequence of order states
            COrderPair order

        # check for pending orders
        Removed.clear()
        for i in self.Pending:
            state = self.Events[i]
            if self.DateTime >= state.DateTime + self.latency:
                # pending order activation
                if state.Action == -1:
                    state.Action = 1
                    state.DateTime = self.DateTime

                    # add order to the active orders list
                    k = self.Events.size()
                    self.Orders[k] = {}   # there are no queue in the bidask-only backtester

                # pending order cancellation
                elif state.Action == -2:
                    state.Action = 0
                    state.DateTime = self.DateTime

                    # Order can be filled during the latency timeout, so it may not be found
                    for order in self.Orders:
                        k = order.first
                        if self.Events[k].OrderID == state.OrderID:
                            self.Orders.erase(k)
                            break

                self.Events.push_back(state)
                Removed.push_back(i)

        for i in Removed:
            self.Pending.erase(i)

    cdef void processOwnOrders(self):
        """Update own orders by the new spread data"""
        cdef:
            COrderlog state
            int orderid, k
            COrderPair order
            vector[int] Removed

        # execute own orders
        for order in self.Orders:
            k = order.first
            state = self.Events[k]

            # execute own virtual order when opposite bid/ask price is equal or worse than order price
            if (
                state.Side == b'B' and self.bestAsk() <= state.Price or  # own buy order exec condition
                state.Side == b'S' and self.bestBid() >= state.Price     # own sell order exec condition
            ):
                # will delete this order after iteration cycle
                Removed.push_back(k)

                state.Action = 2
                state.DateTime = self.DateTime
                state.DealID = 0   # TODO: to use DealID we need to convert format to int64
                state.DealPrice = state.Price
                self.Events.push_back(state)

                # update position
                if state.Side == b'B':
                    self.position += state.Size
                else:
                    self.position -= state.Size

        for k in Removed:
            self.Orders.erase(k)


    cdef public void update(self):
        self.DateTime = self.input_view[0].DateTime

        self.processPendingOrders()
        self.processOwnOrders()
        if self.Events.size() > 0:
            self.output_view[0] = self.Events[self.Events.size() - 1]


cdef class TMakingStrategy(TBaseFeature):
    """Market maker strategy base class"""

    def __init__(self, in_dtype=TBookMetric, pyfunc=None, **kwargs):
        self.__dict__.update(**kwargs)   # store the user-defined class-attributes
        super().__init__()

        self.pyfunc = pyfunc
        self.in_dtype = in_dtype
        self.out_dtype = dtype([(self.name, TBidAsk)])
        self.output = np.zeros(1, dtype=self.out_dtype)
        self.output_view = self.output
        self.Broker = None
        self.ready = True

    def __repr__(self):
        s_params = ', '.join([f'{name}={value}' for name, value in self.__dict__.items()])
        return f'{self.__class__.__name__[1:]}({s_params})'

    cdef public void update(self):
        """Quote pair of orders on best (or pure-python calculated) prices"""

        DEF H = 10   # utility depth for cython (must be equal to source Book height!)

        cdef:
            CBookMetric[H] input = deref(<CBookMetric[H]*>self.input_ptr)

        if self.pyfunc:
            # call user-defined pure-python func with features outputs as 
            # positional arguments and strategy-defined parameters as keyword arguments
            # TODO: args should be a global variable, created during the set_input() call
            args = [feature.output[feature.name][0] for feature in self.Features]

            tm, bid_price, ask_price = self.pyfunc(self.Broker, *args, **self.__dict__)
            self.output_view[0] = CBidAsk(tm, bid_price, ask_price)
        else:
            # simplest logic by default (should be overridden in the derived class)
            self.output_view[0] = CBidAsk(self.Broker.DateTime, input.BidPrice, input.AskPrice)


cdef class TMakingExecutor(TBaseFeature):
    """Single-pair quoting market maker. Accepts CBidAsk value with prices to quote"""

    def __init__(self, limit: int = 10, post_only: bool = True):
        self.limit = limit
        self.post_only = post_only
        self.buy_orderid = self.sell_orderid = 0
        self.buy_price = self.sell_price = 0
        super().__init__()

        self.in_dtype = TBidAsk
        self.out_dtype = dtype([(self.name, TBidAsk)])
        self.output = np.zeros(1, dtype=self.out_dtype)
        self.output_view = self.output
        self.Broker = None
        self.ready = True

    def __repr__(self):
        return f'MakingExecutor(limit={self.limit}, post_only={self.post_only})'

    cdef public void update(self):
        cdef:
            CBidAsk input = deref(<CBidAsk*>self.input_ptr)
            double target_bid = input.BidPrice
            double target_ask = input.AskPrice
            double best_bid = self.Broker.bestBid()
            double best_ask = self.Broker.bestAsk()
            double step_price = self.Broker.step_price

        # Since we are calling the broker's methods here, it is
        # necessary that the broker already has the right time
        self.Broker.DateTime = input.DateTime

        target_bid = floorstep(target_bid, step_price)
        target_ask = ceilstep(target_ask, step_price)

        # do not cross the spread if the 'post_only' parameter specified
        if self.post_only:
            if target_bid >= best_ask:
                target_bid = best_ask - step_price
            if target_ask <= best_bid:
                target_ask = best_bid + step_price

        # quote bid order (when no pending orders only because we can't move unconfirmed orders)
        if not self.Broker.hasPending():
            if self.buy_price != target_bid:
                self.buy_price = target_bid
                if self.buy_orderid > 0:
                    self.Broker.cancelOrder(self.buy_orderid)
                # place a new order only if we will not exceed the limit by this order
                if best_bid > 0 and self.Broker.position + 1 <= self.limit:
                    self.buy_orderid = self.Broker.placeOrder(self.buy_price, 1)

            # quote ask order
            if self.sell_price != target_ask:
                self.sell_price = target_ask
                if self.sell_orderid > 0:
                    self.Broker.cancelOrder(self.sell_orderid)
                if best_ask > 0 and self.Broker.position - 1 >= -self.limit:
                    self.sell_orderid = self.Broker.placeOrder(self.sell_price, -1)

            self.output_view[0] = CBidAsk(input.DateTime, self.buy_price, self.sell_price)
            self.ready = True
        else:
            self.ready = False


cdef class TPipeline:
    """Pipeline class that executes all features by daisy-chain sequence"""

    def __init__(self, Features: list[TBaseFeature], store: bool = False):
        self.Features = Features
        self.ready = True
        self.store = store

        # final pipeline output contains all feature values in one row
        self.out_dtype = dtype(flatList([f.out_dtype.descr for f in Features]))
        self.output = np.zeros(0, dtype=self.out_dtype)

        # daisy-chain initialization
        cdef:
            TBaseFeature feature, prev_feature
            TBroker broker = None

        if len(self.Features) > 0:
            # all the features are daisy-chained
            prev_feature = self.Features[0]
            prev_feature.Features = Features
            for feature in self.Features[1:]:
                feature.Features = self.Features
                kwargs = get_type_hints(feature.set_input)
                if len(kwargs) == 0:
                    feature.set_input(prev_feature)
                else:
                    # Trying to find suitable input features if typehint(s) is provided
                    for param in kwargs:
                        param_type = kwargs[param]
                        for f in self.Features:
                            if isinstance(f, param_type):
                                kwargs[param] = f
                                break
                    feature.set_input(**kwargs)

                prev_feature = feature
                if isinstance(feature, TBroker):
                    broker = feature

            # connect Broker links to strategies
            for feature in self.Features:
                if hasattr(feature, 'Broker'):
                    feature.Broker = broker


    def __repr__(self):
        return f'Pipeline({self.Features.__repr__()})'


    cdef public void update(self):
        """updates all the pipelined features by current input"""
        cdef:
            TBaseFeature feature
            char *row_ptr
            int k, size

        self.ready = True
        for feature in self.Features:
            if isinstance(feature, TBroker):
                feature.update_count += 1
                feature.update()
                if feature.ready:
                    feature.ready_count = (<TBroker>feature).Events.size()
            else:
                # update next feature only when the previous one is ready
                if self.ready or not feature.wait_ready:
                    feature.update_count += 1
                    feature.update()
                    if feature.ready:
                        feature.ready_count += 1
                    self.ready = self.ready and feature.ready  # final result will be False if any feature is not ready

        # store feature output into pipeline output if ready (by byte-copying to ensure performance)
        if self.store and self.ready:
            k = len(self.output)
            self.output.resize(k + 1, refcheck=False)
            row_ptr = self.output.data + k * self.out_dtype.itemsize   # pointer to the empty added line
            for feature in self.Features:
                size = feature.out_dtype.itemsize
                memcpy(row_ptr, feature.output.data, size)
                row_ptr += size


    def step(self):
        self.update()

    def run(self):
        cdef:
            TBaseFeature Feed = self.Features[0] if len(self.Features) > 0 else None

        self.clear()
        while Feed and not Feed.eof:
            self.update()

    cdef public void clear(self):
        """clean internal state of all features"""
        cdef:
            TBaseFeature feature

        self.output.resize(0, refcheck=False)
        for feature in self.Features:
            feature.clear()


def backtest(arcnames, ticker, pyfunc: callable, limit: int = 10, *args, **kwargs) -> tuple:
    """Create pipeline and run backtest, returns Pipeline and Backtest objects"""
    P = TPipeline([
        TFeedBook(arcnames, ticker),
        TMakingStrategy(pyfunc=pyfunc, *args, **kwargs),
        TMakingExecutor(limit=limit),
        B := TBacktestL2()
    ])

    P.run()
    return P, B

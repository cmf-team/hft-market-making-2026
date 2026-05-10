"""
nFlux: High-Performance Market Making Framework

A Cython-optimized framework for implementing pipelined market making strategies
with real-time order book processing and backtesting capabilities.

OVERVIEW
========

nFlux provides a comprehensive toolkit for quantitative trading research and
market making strategy development. The framework is built around a pipeline
architecture that enables efficient processing of Level 2 (L2) order book data
with microsecond precision.

CORE COMPONENTS
===============

1. Data Structures:
   - CBookMetric: Order book snapshot with price/volume levels
   - COrderlog: Market order log entries with timestamps
   - CBidAsk: Bid/ask price pair for quoting

2. Feature Pipeline:
   - TBaseFeature: Base class for all pipeline components
   - TFeedBook: L2 order book data feed with shared memory support
   - TPipeline: Orchestrates feature execution in daisy-chain sequence

3. Trading Components:
   - TBroker: Base broker class for order execution and position management
   - TBacktestL2: L2 backtester with latency simulation
   - TMakingStrategy: Market making strategy base class
   - TMakingExecutor: Single-pair quoting market maker

4. Utility Functions:
   - roundstep(): Round values to specified price steps
   - floorstep(): Round down to price steps
   - ceilstep(): Round up to price steps

KEY FEATURES
============

- High-performance Cython implementation with zero-copy data access
- Shared memory support for efficient data handling
- Configurable latency simulation for realistic backtesting
- Flexible pipeline architecture for strategy composition
- Comprehensive order management and position tracking

PERFORMANCE CHARACTERISTICS
==========================

- Microsecond-level precision for order book processing
- Memory-efficient shared memory buffers
- Optimized C++ data structures for high-frequency operations
- Zero-copy numpy integration for numerical computations
"""

import numpy as np
from numpy cimport dtype, ndarray
from libc.stdint cimport uint16_t, int8_t, int64_t, int32_t, uint32_t
from libcpp.vector cimport vector
from libcpp.set cimport set as ordered_set
from libcpp.map cimport map
from libcpp.pair cimport pair


ctypedef public packed struct CBookMetric:
    int64_t DateTime
    uint16_t Level
    double BidPrice
    double AskPrice
    double BidSize
    double AskSize


cdef public double roundstep(const double value, const double step)
cdef public double floorstep(const double value, const double step)
cdef public double ceilstep(const double value, const double step)


cdef class TBaseFeature:
    """Base feature class. Numpy structures arrays is used as inputs and outputs"""
    cdef:
        public TBaseFeature source  # reference to the source feature
        public list Features        # reference to the Features list
        public bint wait_ready
        void* input_ptr             # private pointer to input value
        public ndarray output       # output is wrapped by numpy ndarray object, but accessed by pointer and typed memoryview
        public dtype in_dtype       # dtype for input
        public dtype out_dtype      # dtype for output
        public str field_name       # input field name (in case the source field is inside a large structure)
        public bint ready           # ready flag
        public str name             # feature name
        public int update_count     # update() calls counter
        public int ready_count      # ready state counter
        public bint eof             # end-of-file flag

    cdef public void update(self)
    """update internal state by newly arrived data"""

    cdef public void clear(self)
    """clean internal state"""


cdef class TFeedBook(TBaseFeature):
    """L2 orderbook snapshots feed"""

    cdef:
        public CBookMetric[::1] output_view
        int index                       # current position
        object arcnames                 # loaded archive names
        str ticker                      # ticker of the loaded instrument
        public double step_price        # step of price
        public int height               # orderbook height
        public bint progress            # enable progress bar
        int64_t prev_tm                 # last update time of progress bar
        object bar                      # progress bar widget object
        object shm                      # shared memory handler
        public ndarray data             # shared memory buffer for storing orderbook snapshots

    cdef public void update(self)
    cdef public void clear(self)


ctypedef ordered_set[int] CQueue
ctypedef vector[COrderlog] CEvents
ctypedef map[int, CQueue] COrders
ctypedef pair[int, CQueue] COrderPair

ctypedef public packed struct COrderlog:
    int64_t DateTime
    long OrderID
    double Price
    uint32_t Size
    int8_t Action
    char Side
    long DealID
    double DealPrice

ctypedef public packed struct CBidAsk:
    int64_t DateTime
    double BidPrice
    double AskPrice


cdef class TBroker(TBaseFeature):
    """Base class for broker, that can feed data and execute orders (must be first item in the pipeline)"""
    cdef:
        public int position                 # current position size (inventory)
        int64_t oid                         # internal orderid counter (for new order placement)
        public int64_t DateTime             # current internal datetime
        CQueue Pending                      # pending orderlog indexes (referenced to Events)
        CEvents Events                      # full orderlog for user activities
        COrders Orders                      # active orders map (by Event index, order queue are stored in each element)
        public double step_price            # price step for the ticker
        public int lot_size                 # lot size for the ticker
        public float fee                    # percent fee for each trade

    cdef public void clear(self)

    cdef public double bestBid(self)
    cdef public double bestAsk(self)

    cpdef public bint hasPending(self)
    """Check if there are pending orders"""

    cpdef public int placeOrder(self, double price, int size)
    """Place new order with specified price and size (negative amount for sell order)"""

    cpdef public void cancelOrder(self, int order_id)
    """Cancel order specified by order_id"""
    
    cpdef public void cancelAll(self)
    """Cancel all active orders"""

    cpdef getEvents(self)
    """Returns full orderlog as numpy structured array"""


cdef class TBacktestL2(TBroker):
    """The L2 backtester class with queue and latency respect"""
    cdef:
        int latency                         # Pending order latency
        CBookMetric[::1] input_view         # input memoryview (points to source.output_view)
        COrderlog[::1] output_view          # own orders history

    cdef public void update(self)

    cdef public double bestBid(self)
    cdef public double bestAsk(self)

    cdef public void processPendingOrders(self)
    """Activate pending orders when the 'latency' microsecond delay expired"""

    cdef void processOwnOrders(self)
    """Update own orders by the new spread data"""


cdef class TMakingStrategy(TBaseFeature):
    """Market maker strategy base class"""
    cdef:
        dict __dict__                   # user-defined attributes
        public TBroker Broker           # Broker reference (to call order methods)
        CBidAsk[::1] output_view        # target quoted prices
        object pyfunc                   # user-defined pure-python function to calculate quoted prices

    cdef public void update(self)


cdef class TMakingExecutor(TBaseFeature):
    """Single-pair quoting market maker. Accepts CBidAsk value with prices to quote"""
    cdef:
        public TBroker Broker           # Broker reference (to call order place/cancel methods)
        public int limit                # maximum allowed position size
        public bint post_only           # set the PostOnly-flag in orders
        CBidAsk[::1] output_view        # quoted prices (rounded to step price)
        int buy_orderid, sell_orderid   # pair of current quoting orders
        double buy_price, sell_price    # current quoting prices

    cdef public void update(self)

cdef class TPipeline:
    """Pipeline class that executes all features by daisy-chain sequence"""
    cdef:
        public list Features
        public bint ready
        public bint store
        public ndarray output   # output (contains history of all feature values)
        public dtype out_dtype  # dtype for output

    cdef public void update(self)
    """updates all the pipelined features by next input"""

    cdef public void clear(self)
    """clear internal state of all features"""

"""
Historical Archive Data Processing Module

This module provides functionality for extracting and processing historical market data
from compressed archive files. It supports both trade data and order book snapshot data
from various exchanges (primarily Binance and Binance Futures).

The module handles:
- Trade data extraction with timestamp conversion and price precision handling
- Order book snapshot data processing with configurable depth levels
- Archive file parsing and metadata extraction
- Price precision calculation and tick size determination
- Parallel processing of multiple archive files

Key Features:
- Fast extraction using 7z command-line utility
- Support for multiple data formats (packed and unpacked)
- Automatic timestamp conversion from deltas to absolute timestamps
- Price precision handling for different exchange formats
- Bounce filtering for order book data
- Parallel processing capabilities for multiple files

Data Types:
- TPackedTrade: Compact trade data format with 32-bit timestamps and prices
- TShortTrade: Expanded trade data format with full datetime and double precision

Main Functions:
- getTick(): Extract trade data for a specific ticker and day
- getSnap(): Extract order book snapshots with configurable depth
- npSnap(): Process multiple archive files with parallel processing
- getDict(): Extract symbol metadata from archive files
- getPrec(): Determine price precision for tickers
- getStepPrice(): Get minimum price step for tickers

Dependencies:
- numpy: For array operations and data structures
- datetime: For timestamp handling
- subprocess: For archive extraction via 7z
- json: For metadata parsing
- utils: For parallel processing utilities

Example Usage:
    # Extract trade data for a single day
    trades = getTick('20240101.binance.7z', 'BTCUSDT')
    
    # Extract order book snapshots
    ts, A, vA, B, vB = getSnap('20240101.binance.7z', 'BTCUSDT')
    
    # Process multiple days with parallel processing
    ts, A, vA, B, vB = npSnap(['20240101.binance.7z', '20240102.binance.7z'], 'BTCUSDT')
"""

import numpy as np
from numpy.typing import NDArray
from datetime import datetime, timezone
from os.path import basename
from subprocess import Popen, PIPE
from json import loads
from .utils import pmap, iterable


TPackedTrade = np.dtype([
    ('Time', np.int32),
    ('Price', np.float32),
    ('Size', np.float32)])

TShortTrade = np.dtype([
    ('DateTime', 'M8[ms]'),
    ('Price', float),
    ('Size', float)
])


def getDay(arcname: str) -> int:
    """Extracts day (as unix milliseconds timestamp) from arcname"""

    s_day = basename(arcname)[:8]
    day = int(datetime.strptime(s_day, '%Y%m%d').replace(tzinfo=timezone.utc).timestamp())
    return day * 1000


def getDict(arcname: str) -> dict:
    """Extracts dictionary information for archive"""

    fname = basename(arcname)
    s_day, exch = fname[:8], fname.split('.')[1]
    dict_fname = f'{s_day}.{exch}.dict'
    buf = getBuf(arcname, fname=dict_fname)
    s_dict = buf.decode('utf-8').split('\n')[0]  # get first line
    J = loads(s_dict)
    return {s['symbol']: s for s in J['symbols']}   # binance


def decimal_places(number: float) -> int:
    """
    Calculate the number of decimal places in a given floating-point number.
    
    Parameters:
    - number (float): The floating-point number for which to count the decimal places
    
    Returns:
    - int value: The number of decimal places in the given number.
    """
    count = 0
    while number != int(number) and count < 20:  # Limit of 20 iterations to avoid infinite loops
        number *= 10
        count += 1
    return count


def getPrec(arcname: str, ticker: str) -> int:
    """
    Retrieves the price precision for a given ticker from the archived data.
    
    Parameters:
        arcname (str): The name of the archive file containing daily historical data
        ticker (str): The ticker symbol for which the price precision is requested

    Returns:
        int value: The price precision of the ticker, expressed as an integer
        number of decimal places (for example, 2 for the 0.01 price step, etc.)
    """
    D = getDict(arcname)[ticker]
    if 'pricePrecision' in D:
        # binance_futures
        return D['pricePrecision']
    elif 'filters' in D:
        # binance
        return decimal_places((float(D['filters'][0]['tickSize'])))
    else:
        raise ValueError(f"Unknown ticker: {ticker}")


def getStepPrice(arcname: str, ticker: str) -> np.double:
    """Retrieves the price step for a given ticker from the archive"""
    D = getDict(arcname)[ticker]
    if 'MINSTEP' in D:
        return D['MINSTEP']
    else:
        P = getPrec(arcname, ticker)
        return 10 ** (-P)
        

def getBuf(arcname: str, ticker: str=None, ext: str=None, fname: str=None) -> bytes:
    """Unpacks archive file for specified ticker/type to memory buffer
    
    Parameters:
        arcname: str - name of the archive file
        ticker: str - ticker symbol
        ext: str - type of the data to be extracted (file extension)
        fname: str - name of the file to be extracted
        
    Returns:
        bytes: memory buffer with the extracted data
    """

    s_day = basename(arcname)[:8]
    if fname is None:
        fname = f'{s_day}.{ticker}.{ext}'

    # fast extraction by the 7z command line utility (py7zr is much slower)
    command = ['7z', 'e', '-so', arcname, fname]
    stdout, stderr = Popen(command, stdout=PIPE, stderr=PIPE).communicate()
    return stdout


def getTick(arcname: str, ticker: str, prec: int=2) -> np.ndarray:
    """Load and returns a public trades tick data for one specified day and ticker"""

    # read the source archive to memory buffer
    buf = getBuf(arcname, ticker, 'trade')
    count = len(buf) // TPackedTrade.itemsize
    T = np.frombuffer(buf, dtype=TPackedTrade, count=count) if count > 0 else np.empty(0, dtype=TPackedTrade)

    # Change the type of output values to double and restore datetime from deltas
    day = getDay(arcname)
    T = np.core.records.fromarrays([
        (np.int64(day) + T['Time']),
        np.round(T['Price'].astype(np.double), prec),
        T['Size']
    ], dtype=TShortTrade)

    return T.view(np.recarray)


def getSnap(arcname, ticker, height=10, prec=2, count=None):
    """Returns top-N best bidasks and sizes as numpy arrays (ts, A, vA, B, vB)
    Parameters:
        arcname: str - name of the archive file
        ticker: str - ticker symbol
        height: int - number of levels to be included in the order book snapshots
        prec: int - price precision
        count: int - number of snapshots to be returned

    Returns:
        ts: np.ndarray - timestamps
        A: np.ndarray - ask prices
        vA: np.ndarray - ask sizes
        B: np.ndarray - bid prices
        vB: np.ndarray - bid sizes
    """

    # L1 orderbook snapshots processing
    buf = getBuf(arcname, ticker, 'ts')
    if len(buf) > 0:
        req_height = int(height)
        count = len(buf) // 8
        ts = np.frombuffer(buf, dtype='M8[us]', count=count)
        buf = getBuf(arcname, ticker, 'A')
        src_height = len(buf) // count // 8
        use_height = min(req_height, src_height)
        shape = src_height, count
        A = np.ndarray(shape, dtype=np.float64, buffer=buf)[:use_height]

        buf = getBuf(arcname, ticker, 'vA')
        vA = np.ndarray(shape, dtype=np.float64, buffer=buf)[:use_height]

        buf = getBuf(arcname, ticker, 'B')
        B = np.ndarray(shape, dtype=np.float64, buffer=buf)[:use_height]

        buf = getBuf(arcname, ticker, 'vB')
        vB = np.ndarray(shape, dtype=np.float64, buffer=buf)[:use_height]
        return ts, A, vA, B, vB

def npSnap(arcnames: str|list,
           ticker: str,
           height: int = 10,
           bounce_filter: bool = True, 
           sample_ts: NDArray = None, 
           **kwargs) -> any:
    """
    Retrieves orderbook snapshots from historical data for specified tickers.

    This function reads archived data and returns top-N best bid and ask prices and sizes
    for the specified tickers as numpy arrays. Optionally, it can filter out bounce events
    and align the snapshots to a given timestamp series.

    Parameters
    ----------
    arcnames: str|list
        The name(s) of the archive file(s) to be processed. Can be a single filename or a list of filenames.
    ticker: str
        The ticker symbol to be processed.
    height: int, optional, default 10
        The number of levels to be included in the order book snapshots.
    bounce_filter: bool, optional, default True
        If True, filter out bounce events in the order book data.
    sample_ts: NDArray, optional, default None
        An array containing timestamps to align the snapshots to. If not provided and bounce_filter is True,
        will create a timestamp series with moments at which the price changes (skipping bounce events).

    Returns
    -------
        The output depends on the input combination of arcnames and tickers:
        - If one ticker are provided, a single recarray tuple (ts, A, vA, B, vB) is returned.
        - If multiple tickers are provided, a list of recarray tuples is returned.
        Each recarray contains the following fields:
        ts (timestamps), A (ask prices), vA (ask sizes), B (bid prices), and vB (bid sizes).
    """

    progress = len(arcnames) > 1  # disable progress bar for single-day request
    X = pmap(getSnap, arcnames, ticker, height, bounce_filter, sample_ts, **kwargs, progress=progress, postfix=ticker)

    # many arcnames, one ticker
    if iterable(arcnames):
        # filter zero-sized arrays before parallel concatenation
        return pmap(lambda x: np.concatenate([item for item in x if item.shape[-1] > 0], axis=-1),
                    zip(*X),
                    backend='threading', progress=False)
    else:
        return X[0]


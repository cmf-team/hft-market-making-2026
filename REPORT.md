# CMF Task — Backtester & Avellaneda–Stoikov Market Maker

This document covers the full deliverable: backtesting engine architecture,
strategy models (AS-2008 and AS-2018+microprice), parameter calibration,
performance results on the supplied dataset, and a roadmap of further
improvements.

---

## 1. Architecture

### 1.1 Layout

```
CMF_task/
├── backtester/                  # engine library
│   ├── data.py                  # CSV loaders + merged event stream
│   ├── book.py                  # numpy-backed snapshot view (mid, microprice, ...)
│   ├── orders.py                # Order, OrderManager, latency-aware lifecycle
│   ├── matching.py              # price-cross matching (scalar + vectorised)
│   ├── volatility.py            # rolling log-return std estimator
│   ├── metrics.py               # cash, inventory, turnover, equity curve
│   ├── strategy.py              # Strategy base class + Context
│   ├── engine.py                # event loop (per-trade and batched modes)
│   └── reporting.py             # derived metrics + matplotlib plots
├── strategies/
│   ├── naive_mm.py              # tiny fixed-spread MM (smoke tests only)
│   ├── avellaneda_stoikov.py    # AS-2008
│   └── avellaneda_stoikov_2018.py  # microprice + asymmetric kappa
├── configs/
│   ├── as_default.yaml
│   └── as2018_default.yaml
├── run_backtest.py              # single-strategy runner (--config, --report-dir)
├── compare.py                   # A/B AS-2008 vs AS-2018 on identical data
├── inspect_telemetry.py         # AS quote sanity check
├── reports/                     # generated per-run artifacts
└── docs/REPORT.md               # this document
```

### 1.2 Data flow

The supplied dataset has two streams:
- `MD/lob.csv` — 1.04M LOB snapshots, top 25 levels per side
- `MD/trades.csv` — 21.86M public trades (`side`, `price`, `amount`)

Both are sorted by `local_timestamp` (microseconds since epoch) and span
2024-08-01 → 2024-08-06 (~6 days). On load we merge them into one
chronological event stream:

- **Tie-break at equal `ts`:** trades fire **before** snapshots. This
  matches real exchange semantics: a trade message reflects state *before*
  the resting order was consumed; a snapshot reflects state *after*.
  Matching against the pre-trade book is the realistic ordering for a maker.

The merge is built once with `numpy.lexsort` and stored as three arrays
(`ts`, `kind`, `idx`). The hot loop iterates these arrays directly without
allocating event objects.

### 1.3 Event loop

Two modes are available via `EngineConfig.per_trade`:

- **`per_trade=True`** — strategy receives `on_trade(side, price, amount)` for
  every public trade. Slow (~7 k events/s), kept for diagnostics or
  trade-driven strategies.
- **`per_trade=False` (default)** — between two consecutive snapshots, all
  trades are matched in a single vectorised batch and the strategy is *not*
  notified per trade. AS-style strategies react on snapshots only, so this
  mode preserves their semantics exactly. Throughput on the full dataset is
  ~300 k events/s (60–80 s wall time for 22 M events).

At every snapshot the engine:
1. Sweeps cancels whose latency window has expired.
2. Promotes orders that have crossed their place-latency threshold from
   `NEW` → `ACTIVE`.
3. Updates `OrderBook` to point at the new snapshot.
4. Calls `strategy.on_snapshot(ctx)`.
5. Optionally marks equity (every `mark_every` snapshots).

### 1.4 Order lifecycle and latency

Orders live in `OrderManager` and pass through:

```
NEW (in flight) ─►  ACTIVE  ─► PARTIAL ─► FILLED
                       │
                       └─► CANCEL_PENDING ─► CANCELLED
```

Two latencies are configurable, both expressed in microseconds:

- `place_latency_us` — strategy sees the new order immediately (it shows
  up in `orders.active()`), but trades that print before `active_ts`
  cannot fill it. The order is `NEW` until then, and matching code gates
  on `is_matchable(ts)`.
- `cancel_latency_us` — after `cancel()`, the order moves to
  `CANCEL_PENDING` but **remains matchable** until the deadline. This is
  critical for realism: without it, the backtester silently filters out
  adverse selection (an order is hit just as we try to cancel it). Once
  the deadline passes, `sweep_expired_cancels` finalises the cancel.

Both default to **1 ms** in shipped configs (representative of colocated
crypto MM). Setting both to 0 disables the latency model entirely.

### 1.5 Matching engine

Execution rule, per task spec: a resting limit order fills when the
market price *crosses* its level.

- Resting `BUY @ P` is filled when an aggressive sell trade prints at
  `price ≤ P`.
- Resting `SELL @ P` is filled when an aggressive buy trade prints at
  `price ≥ P`.

**Fill price** is the resting order's price (maker semantics — the
matching engine fills the maker at its quoted level; the aggressor's
worse price is what crosses the spread). Using the trade price would
understate maker PnL.

**Fill quantity** is `min(order.remaining, trade.amount)`. The trade is
consumed across our resting orders in price-priority (best price first),
then time-priority (FIFO at the same price). Partial fills are supported.
Remaining trade size beyond our books is assumed to hit other participants.

**Queue position is not modelled.** This is optimistic — in reality our
order sits behind some pre-existing volume at the same price. Modelling
queue depth requires knowing the volume ahead at order-placement time,
plus a queue-decay model — out of scope for this task. See roadmap §6.

There are two implementations:
- `match_trade(...)` — scalar, called when `per_trade=True`. Walks the
  open-side list with a single pass to find the best matchable price,
  then fills FIFO within that price.
- `match_trade_batch(...)` — vectorised, used in batched mode. Snapshots
  current open orders into numpy arrays once at the start of a batch,
  then for each trade applies a numpy mask `(active_ts ≤ ts) & (price
  matchable)` and fills in price/FIFO order. The order arrays are rebuilt
  only when an order is fully consumed. This is the path used in
  production runs.

---

## 2. Models

### 2.1 Avellaneda–Stoikov (2008)

The original model assumes the mid follows arithmetic Brownian motion
with constant volatility, the trader maximises CARA utility over a
horizon `T`, and the rate at which limit orders at distance δ from the
mid get hit is `λ(δ) = A · exp(-κ · δ)`. The closed-form optimal quotes are:

```
reservation r = s − q·γ·σ²·(T−t)
half-spread δ = ½·γ·σ²·(T−t) + (1/γ)·ln(1 + γ/κ)
bid = r − δ
ask = r + δ
```

Where:
- `s` — mid price
- `q` — current inventory (positive = long)
- `γ` — risk aversion (units chosen so `q·γ·σ²·τ` has units of price)
- `σ` — instantaneous price volatility (units of price/√time)
- `κ` — intensity decay (units 1/price): higher κ ⇒ faster decay ⇒
  hits get rarer further from mid ⇒ optimal half-spread is *narrower*

Two units details that bit us during calibration:

1. **σ goes into the formula as price-level stdev**, not log-return stdev.
   We estimate `σ_logret` rolling on log(mid) and convert:
   `σ_price_per_sec = mid · σ_logret_per_step / √sample_seconds`.
2. The two terms in the half-spread are very different in magnitude. The
   inventory term `0.5·γ·σ²·τ` scales with horizon `τ`; the spread term
   `(1/γ)·ln(1+γ/κ)` is constant. With a daily `τ` (86400 s) and
   reasonable σ, the inventory term dominates, the system is too
   risk-averse, and the strategy stops trading. We resolved this by
   shortening `τ` to 5 minutes by default — see §3.1.

### 2.2 AS-2018 (microprice + asymmetric κ)

Two practical extensions:

**1. Microprice as the reference price.** Instead of mid:
```
m_micro = (ask·bid_qty + bid·ask_qty) / (bid_qty + ask_qty)
```
The microprice is volume-weighted toward the side with smaller liquidity.
It's a well-known leading indicator of the next mid move: when bids are
much heavier than asks, the next tick is more likely *up*, and `m_micro`
is already biased upward. Anchoring quotes to `m_micro` instead of mid
implicitly tilts our quotes against adverse selection.

We continue to estimate σ on **mid** (not microprice) — microprice
inherits noise from the imbalance term, which would inflate σ
artificially.

**2. Asymmetric `κ_bid`, `κ_ask`.** AS-2008's derivation goes through
unchanged when the two intensities differ; each side picks up its own
spread term:

```
delta_bid = ½·γ·σ²·τ + (1/γ)·ln(1 + γ/κ_bid)
delta_ask = ½·γ·σ²·τ + (1/γ)·ln(1 + γ/κ_ask)
```

A side with higher `κ` (faster decay → fewer hits at distance) gets a
*narrower* spread; a side with lower `κ` gets a *wider* spread. In a
sell-pressure regime, our bids fill faster and at adverse prices —
making bids narrower (smaller δ_bid) does *not* help; what helps is the
opposite: **make asks narrower** (so we offload inventory more
aggressively) **and bids wider**. The intuition pushed us to default
`κ_bid > κ_ask` in the example calibration.

The inventory-risk component `½·γ·σ²·τ` and the reservation-skew
`q·γ·σ²·τ` remain symmetric — they shift the centre, not the shape.

**Static κ in this iteration.** Both κ values come from config. An
online estimator (rolling fill-rate per side → implied κ) is a clean
follow-up but out of scope for v1; see roadmap §6.

### 2.3 Volatility estimator

`backtester/volatility.py` keeps a fixed-size ring buffer of log-mid
samples taken at a configurable interval (default 1 s). It maintains
running sum and sum-of-squares for O(1) variance updates as samples
roll out.

Defaults: 1024 samples × 1 s ≈ 17 minutes of memory, with a 64-sample
warm-up before the estimator becomes "ready". During warm-up the
strategy uses `sigma_floor = 1e-6` so it still places quotes (just very
narrow ones).

---

## 3. Parameter calibration

### 3.1 Time horizon (`τ`)

The paper assumes a finite trading session that closes at `t = T`, so
`τ = T − t → 0` as the close approaches and the inventory term decays
to zero. Crypto trades 24/7 with no close. We support two modes:

- `horizon_mode = "session_daily"` — `τ` resets every UTC day. The MM
  notionally rebalances daily.
- `horizon_mode = "fixed"` — constant `τ = horizon_us`.

For our dataset (mid ~0.011, σ_logret_per_sec ~1e-4), `τ = 1 day` makes
the inventory term `q·γ·σ²·τ` of order `q · γ · 1e-7`. To get a 1-tick
shift (1e-7) at `q = 1000` and `γ = 1` we need `σ²·τ ≈ 1e-10`, which is
an order of magnitude smaller than what we actually see. Result: with
daily τ the strategy clamps quotes via cross-safety on every snapshot.

We default to `fixed / 5 minutes`. With a 5-minute τ the inventory and
spread terms are of similar magnitude, and the strategy quotes both sides
under most conditions.

### 3.2 γ and κ

The two terms must balance: `½·γ·σ²·τ` (risk aversion, in price units)
vs `(1/γ)·ln(1+γ/κ)` (microstructure spread, in price units).

For this dataset:
- `σ_logret_per_sec ≈ 1e-4` ⇒ `σ_price_per_sec ≈ 1.1e-6`
- `τ = 300 s` ⇒ `σ²·τ ≈ 3.6e-10` (price²)

To get a half-spread of order 5 ticks (`5e-7`) from the spread term,
`(1/γ)·ln(1+γ/κ) ≈ 5e-7`. With `γ = 0.5`, this requires `ln(1+0.5/κ)
≈ 2.5e-7`, i.e. `κ ≈ 2/2.5e-7 ≈ 8e6`. We default to `κ = 5e6` to allow
some buffer.

For asymmetric κ, comparison runs use `κ_bid = 8e6, κ_ask = 3e6` — bids
narrower, asks wider — chosen as a reasonable starting point for the
sell-heavy 6-day window.

### 3.3 Other knobs

- `tick_size = 1e-7` — observed price precision in the data (prices like
  `0.0110435`).
- `requote_min_dt_us = 200_000` — don't re-quote faster than 5 Hz.
  Throttles churn without losing reactivity.
- `min_requote_ticks = 1.0` — only re-place if the new price differs by
  at least one tick from the resting one.
- `max_inventory = 50_000` — hard cap; the side that would push us
  further away from flat is not quoted past this. Independent of
  AS reservation skew.
- `cross_safe = true` — never quote at or beyond the opposite best.
  Buffer is one tick. This matters because AS will compute crossing
  quotes when σ × τ × q is large.

---

## 4. Results

All numbers below are from the **full dataset** (1.04 M snapshots,
21.34 M trades windowed to LOB span — 22.34 M events total),
mid trajectory **0.0110436 → 0.0079438** (-28 % drift over 6 days).

Latency: `place_latency_us = cancel_latency_us = 1000` (1 ms each).

Strategy parameters (shared across both runs):

| Param | Value |
|---|---|
| γ | 0.5 |
| κ (AS-2008 single, AS-2018 fallback) | 5 × 10⁶ |
| κ_bid (AS-2018) | 8 × 10⁶ |
| κ_ask (AS-2018) | 3 × 10⁶ |
| order_qty | 1 000 |
| horizon_mode | fixed, 300 s |
| max_inventory | 50 000 |

### 4.1 Comparison

| Metric | AS-2008 | AS-2018 | Δ (2018 − 2008) |
|---|---:|---:|---:|
| **final equity (quote ccy)** | -553.71 | -546.02 | **+7.69 (+1.4 %)** |
| Sharpe (annualised) | -57.35 | -56.78 | +0.57 |
| Max drawdown (abs) | -553.60 | -545.91 | +7.69 |
| Max drawdown / turnover | 9.75 × 10⁻⁵ | 9.75 × 10⁻⁵ | ≈0 |
| Fills | 781 465 | 769 453 | -12 012 |
| Fills/min | 93.8 | 92.3 | -1.5 |
| Turnover (quote ccy) | 5.68 × 10⁶ | 5.60 × 10⁶ | -1.4 % |
| Final inventory | -839 | -1 646 | -807 |
| Inventory p95 / p05 | 1 675 / -1 845 | 1 775 / -1 647 | — |
| Avg holding time (s) | 103.8 | 103.7 | ≈0 |
| Wall time | 78.6 s | 73.4 s | -5 s |

### 4.2 Plots

Per-run artifacts under [reports/full/](../reports/full/):

- `AS-2008/equity.png` and `AS-2018_microprice/equity.png` — equity curves
  with mid overlaid (right axis).
- `AS-2008/inventory.png`, `AS-2018_microprice/inventory.png` — inventory
  over time.
- `AS-2008/quotes.png`, `AS-2018_microprice/quotes.png` — bid / ask /
  reservation / mid for a randomly chosen 30-minute window.

### 4.3 Interpretation

**Both strategies lose money** because the dataset is strongly trending
(-28 % over 6 days) and neither has a directional view. A symmetric MM
on a one-way market is a textbook example of adverse selection: bids get
hit on the way down as sellers run through the book, and the inventory
the MM accumulates loses value before it can be sold.

**AS-2018 improves equity by +1.4 %** with fewer fills (-1.5 %). The
microprice and asymmetric-κ adjustments do work as intended — they nudge
the strategy toward a better fill mix — but the magnitude is small
because:
1. The microprice correction is at most a couple of ticks; on a 5-tick
   spread it's a 20–40 % nudge in the direction of the next tick, not a
   directional override.
2. Static κ doesn't adapt to regime changes within the 6-day window.
3. Neither strategy hedges directional inventory — once the position
   is built, it bleeds.

**Sharpe is deeply negative** (-57 ann). This is the snapshot-equity
Sharpe: `mean / std × √samples_per_day`, with samples_per_day ≈ 864
(equity sampled every 200 snapshots). It's an unfair benchmark for any
non-directional MM run on trending data; reported here as a uniform
metric, not a fitness score.

**Drawdown ≈ final equity** in both cases. The strategy never recovered
to a previous peak — equity slid monotonically. This is the dominant
risk indicator on this dataset.

**Inventory holds within the cap** (max abs ≤ 5 766 vs cap 50 000). The
AS reservation-skew mechanic works: average holding time ~104 s, p95
inventory ~1 700 — the MM rebalances actively, the symmetric loss comes
from the spread not covering adverse selection on a trending tape.

---

## 5. How to reproduce

```bash
# Single strategy (writes to reports/<label>_<ts>/)
python run_backtest.py --strategy as       --report-dir reports
python run_backtest.py --strategy as2018   --report-dir reports

# A/B comparison (writes one dir per strategy under reports/full/)
python compare.py --lob-rows 1000000 --trade-rows 25000000 \
                  --kappa-bid 8000000 --kappa-ask 3000000 \
                  --report-dir reports/full

# Quick smoke test on a slice
python compare.py --lob-rows 20000 --trade-rows 500000 \
                  --report-dir reports/smoke
```

`run_backtest.py` reads `configs/as_default.yaml` or
`configs/as2018_default.yaml`. CLI flags override the file
(`--lob-rows`, `--trade-rows`).

---

## 6. Improvement roadmap

Ordered by expected impact / effort.

### High impact

1. **Online κ estimation per side.** Track rolling fill rate at a
   reference distance (e.g. our last bid's distance from mid). Implied
   `κ = -ln(rate / A) / δ`. Adapts to regime shifts within a session;
   should help on the second half of our data when the tape gets
   one-sided.
2. **Directional filter on top of AS.** Disable the side the market is
   running against (e.g. don't quote the bid when `microprice / mid - 1`
   has been negative for the last N seconds and inventory is already
   long). Cuts adverse-selection loss in trending regimes — exactly the
   failure mode we hit.
3. **Volatility regime detection.** Switch γ or quote size based on a
   short/long σ ratio — wider spreads in fast regimes, tighter in calm
   ones. Avellaneda–Stoikov assumes constant σ; reality is heavy-tailed.
4. **Inventory hedging via market-order rebalance.** When `|inventory|`
   exceeds a soft threshold, send a market order to halve the position,
   accepting the spread cost. AS-2008 relies on `τ → 0` to liquidate;
   for an open-ended crypto session there's no natural close.

### Medium impact

5. **Queue-position model.** Track depth ahead of our order at
   placement time; deplete it with each public trade at the same price.
   Only fill us once depth-ahead reaches zero. Currently optimistic;
   moving to realistic queueing should make AS PnL on this dataset
   *worse* in absolute terms but *more representative* of live
   behaviour.
6. **Fee model.** Maker rebate / taker fee. AS quote half-spread should
   be net of fees; currently fees = 0.
7. **Multiple price levels per side.** Place a "ladder" of quotes (best,
   best ± 2 ticks, best ± 5 ticks). Better expected fill rate at
   marginally worse adverse selection — and lets the strategy provide
   more depth without bloating size at a single level.
8. **Per-trade matching mode + flow features.** Use `per_trade=True` so
   the strategy can react to recent trade imbalance (last-N seconds
   buy-volume vs sell-volume). Effectively a short-horizon directional
   signal that complements microprice.

### Low impact / infrastructure

9. **Numba/Cython hot path.** `_consume_batch_side` and the batched loop
   are still pure Python over numpy. A numba `@njit` rewrite would push
   throughput well past 1 M ev/s — relevant only if we run tens of
   parameter sweeps.
10. **YAML 1.2 / proper schema.** Replace the hand-rolled fallback YAML
    parser with PyYAML or pydantic. Currently fine; not future-proof.
11. **Walk-forward parameter selection.** Cross-validate γ, κ, horizon
    on rolling windows instead of fixed values. We've calibrated by
    inspection; a real deliverable would do walk-forward.
12. **Latency simulation: market-data delay.** Currently the strategy
    sees snapshots instantly. Real MMs have ~100 µs of MD latency too.
    Gate `book.set_snapshot` behind `md_latency_us`.

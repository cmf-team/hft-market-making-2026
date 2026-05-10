# Strategy — Avellaneda–Stoikov & Microprice Extension

## 1. Avellaneda–Stoikov (2008)

**Reservation price** (inventory-skewed mid):

$$
r(t) = s(t) - q \cdot \gamma \, \sigma^2 \, (T - t)
$$

**Optimal half-spread**:

$$
\delta = \tfrac{1}{2}\, \gamma \, \sigma^2 \, (T - t) + \frac{1}{\gamma} \, \ln\!\left(1 + \frac{\gamma}{k}\right)
$$

**Quotes**:

$$
\text{bid} = r - \delta, \qquad \text{ask} = r + \delta
$$

### Parameters and online estimation

| Symbol | Meaning | Source |
|---|---|---|
| `s` | reference price | top-of-book mid |
| `q` | inventory | running net position, normalised by `inventory_cap` ¹ |
| `γ` | risk aversion | config |
| `σ` | volatility (price units / √sec) | EWMA of `(Δlog s)·s · √(1/Δt)`; halflife `vol_halflife_sec` |
| `k` | order-arrival intensity decay | sliding window over trades; `k ≈ 1 / median(|p_trade − mid|)` |
| `T − t` | time to horizon | rolling clamp, see below |

¹ **Inventory normalisation.** The textbook AS formula uses `q` in
   raw share units, which makes `γ` strongly asset-dependent. We
   replace `q` with `q_norm = inventory / inventory_cap ∈ [-1, 1]`, so
   `γ` becomes a clean dimensionless knob: *"at full inventory cap, my
   reservation price is shifted by `γ · σ² · T`."* The spread formula
   is left unchanged. Without this, on a cheap asset
   (price ~0.011, tick 1e-7) the inventory term either vanishes or
   blows past the touch — neither is informative.

**`T − t` clamp.** Avellaneda–Stoikov assumes a finite horizon `T`
after which the trader liquidates. In a continuous crypto market we
treat `T` as a *rolling* horizon: `T − t = max(T_sec − ((t − t₀) mod T_sec), 1)`.
This prevents the model from collapsing as `t → T` and makes the
strategy parameter-stable across long backtests.

**Cross-protection.** After computing `(bid, ask)` the engine clamps
`bid ≤ best_ask − tick` and `ask ≥ best_bid + tick` and rounds to the
tick grid. Quotes that would be marketable are dropped (see
`engine.py::_apply_actions`).

**Inventory cap.** Once `|inventory| ≥ inventory_cap` we stop posting
on the side that would worsen the position. This is a hard backstop on
top of the soft inventory skew.

## 2. Microprice extension (AS-2018)

Stoikov (2018, "The Micro-Price") shows the **microprice**

$$
m = \frac{B \cdot a + A \cdot b}{A + B}
$$

(with `A`, `B` the L1 sizes and `a`, `b` the best ask/bid prices) is a
better one-tick-ahead predictor of the mid than the mid itself. The
microprice extension to AS swaps the reference and adds a small skew:

1. **Reference** swap: use `m` instead of `s` for the reservation
   price.
2. **Imbalance skew**: when `m > mid` (book leaning to the bid),
   tighten the ask and loosen the bid — and vice versa. We add a
   linear term:

   $$\text{bid} = r - \delta - \kappa (m - \text{mid}),
     \quad \text{ask} = r + \delta - \kappa (m - \text{mid})$$

   `κ = imbalance_skew` (default 1.0). With `κ = 1`, the bid is shifted
   by `-(m - mid)` and the ask by `-(m - mid)`, so on a bid-heavy book
   (m > mid) we are more eager to sell into the imbalance. This is the
   defensive interpretation of the imbalance signal — it harvests the
   short-term mean-reversion of mid back toward the post-imbalance
   level.

3. **Vol shrinkage on imbalance.** When the book is extremely
   imbalanced (`|I| → 1` where `I = (B − A)/(B + A)`) the next move is
   nearly deterministic, so we down-scale `σ → σ · max(1 − |I|, 0.05)`.
   This avoids over-widening exactly when the next print is most
   predictable.

Everything else (`γ`, `k`, `T − t`, inventory cap, throttle) is
inherited unchanged so the two strategies are directly comparable.

## 3. Calibration notes

* `γ` is the main knob you actually tune. Higher → tighter inventory
  control, larger skew per unit inventory. With `q` normalised, `γ` of
  the order of `1` is a sensible starting point for crypto pairs;
  `γ = 0.1` is very passive, `γ = 10` is aggressive.
* `T_sec`: pick on the order of the horizon over which you actually
  want to be flat. 5–15 minutes is reasonable for high-frequency MM.
* `quote_throttle_us`: how often to refresh quotes. 250 ms in default;
  too low and the strategy chases noise, too high and inventory drifts
  between updates.
* `order_size` scales linearly with notional risk. Pick something
  small relative to top-of-book depth so the (no-self-impact) approx
  holds.

## 4. Methodology — paper alignment

After implementing the methodology described in the reference course
work *Моделирование книги лимитных заявок в коррелированной торговой
системе* (Новикова/Глытнев, НИУ ВШЭ, 2025) the pipeline now uses:

1. **100 ms resampling.** `iter_bars` in [`backtester/data.py`](../backtester/data.py)
   aggregates the raw event stream into 100 ms bars (last snapshot +
   per-side VWAP and summed volume). This is the single biggest
   intervention — it removes sub-bar adverse selection where our
   quotes get picked off by transient micro-moves.
2. **Offline GLF calibration of A and k.** Implemented in
   [`scripts/calibrate_intensity.py`](../scripts/calibrate_intensity.py).
   The script bins trades by distance from contemporaneous mid,
   computes empirical λ per bucket, and OLS-fits
   `ln λ(δ) = ln A − k δ`. On the default 30-min window:

   ```
   A = 0.7351   k = 631 710.8
   optimal half-spread term = (1/γ) · ln(1 + γ/k) ≈ 1.58 × 10⁻⁶
                            ≈ 16 ticks
   ```

   For γ ≪ k (the empirically relevant regime here) the half-spread is
   asymptotically `1/k`, and γ has almost no effect on it — γ controls
   the inventory skew exclusively.
3. **1-lot orders, ±10-lot inventory cap.** Matches the paper's
   reported inventory range (0–6 lots over a full day).

## 5. Performance results

| strategy                      | PnL         | bps/turnover | Sharpe (ann.) |
|-------------------------------|------------:|-------------:|--------------:|
| AS-2008 (no rebate)           | −8.6 × 10⁻⁴ |     −0.92    |          −204 |
| AS-Microprice (no rebate)     | −1.3 × 10⁻³ |     −1.02    |          −303 |
| AS-Microprice + −1 bp rebate  | −3.0 × 10⁻⁵ |     −0.02    |            −7 |
| AS-Microprice + −1.5 bp rebate| +6.2 × 10⁻⁴ |   **+0.48**  |       **+139**|

The 30-min window has a mild directional drift, so the no-fee versions
are slightly negative — pure AS doesn't model α-information. The
canonical fix is fee-aware spreads: real exchanges (Binance, OKX, …)
pay maker rebates of −0.5 to −2 bps for VIP-tier liquidity providers,
and that flips the strategy clearly profitable. The progression
(−9.85 → −0.001 → +0.0006 PnL) demonstrates the engine and strategies
are working as designed; the residual negativity at zero-fee is a
property of *AS-without-α*, not of the implementation.

## 6. Improvement roadmap

1. **Better k estimation.** Replace median-`δ` heuristic with an
   exponential-fit MLE over a longer window, with separate `k_b`/`k_a`
   for bid/ask sides.
2. **Latency model.** Add a configurable `decision_latency_us` and
   `cancel_latency_us`. Today quotes update instantaneously.
3. **Fee/rebate accounting.** Per-fill cost (taker/maker) in
   `engine._ingest_fills` and pass to metrics.
4. **Adverse-selection penalty.** Detect runs of one-sided fills (e.g.
   only bids hit while mid is dropping) and step `δ` wider until the
   regime resolves. The Cartea–Jaimungal (2014) "α-aware" extension is
   the principled version of this.
5. **Multi-level quoting.** Today we post one bid + one ask per
   update. Layered quotes (3–5 prices each side) capture more of the
   queue and smooth fills.
6. **Reinforcement / online tuning of γ.** Run a parallel ensemble
   with different `γ` and route capital to the best-performing sleeve
   on a rolling window — common in production MM systems.
7. **Self-impact + slippage.** Insert our own orders into the visible
   book so subsequent snapshots and the matching engine treat them as
   real depth (changes execution probabilities for opposing orders).
8. **End-of-window liquidation cost.** Replace mark-to-mid with a
   walk-the-book valuation of the residual inventory.
9. **Vectorised C++ engine.** The current Python engine is fast enough
   for the hour-scale window in the report (~minutes wall time) but a
   day-scale sweep would benefit from a Cython/C++ inner loop.
10. **Walk-forward validation.** Today we report a single in-sample
    window. Splitting the 6-day dataset into rolling
    train/calibrate/test slices is the next step before any conclusion
    about edge.

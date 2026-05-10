"""Online rolling-volatility estimator over mid-price log returns.

Maintains a fixed-size ring buffer of recent log-mid samples taken at a
configurable minimum sample interval. Returns annualised-style sigma per
unit time appropriate for AS-style models, where sigma^2 is the variance
of mid-price increments per unit of model time.

Two flavours are exposed:
  * `sigma_per_step`: stdev of one-step log returns (per sample interval).
  * `sigma_per_us`:   stdev normalised to per-microsecond scale, so that
                       sigma^2 * dt_us approximates variance over `dt_us`.

The default knobs (1-second sample interval, 1024 samples ≈ 17 minutes
of memory) are reasonable for crypto MM at sub-second cadence.
"""
from __future__ import annotations

from collections import deque
import math


class RollingVol:
    def __init__(
        self,
        sample_interval_us: int = 1_000_000,   # 1s
        window: int = 1024,
        min_samples: int = 32,
    ) -> None:
        self.sample_interval = int(sample_interval_us)
        self.window = int(window)
        self.min_samples = int(min_samples)

        self._returns: deque[float] = deque(maxlen=self.window)
        self._last_log_mid: float | None = None
        self._last_sample_ts: int = 0

        # Running sums for O(1) variance.
        self._sum: float = 0.0
        self._sumsq: float = 0.0

    def update(self, ts: int, mid: float) -> None:
        if mid <= 0:
            return
        if self._last_log_mid is None or self._last_sample_ts == 0:
            self._last_log_mid = math.log(mid)
            self._last_sample_ts = ts
            return
        if ts - self._last_sample_ts < self.sample_interval:
            return
        log_mid = math.log(mid)
        r = log_mid - self._last_log_mid
        self._last_log_mid = log_mid
        self._last_sample_ts = ts

        # Maintain running sum/sum-of-squares as the deque rolls.
        if len(self._returns) == self._returns.maxlen:
            old = self._returns[0]
            self._sum -= old
            self._sumsq -= old * old
        self._returns.append(r)
        self._sum += r
        self._sumsq += r * r

    @property
    def n(self) -> int:
        return len(self._returns)

    @property
    def ready(self) -> bool:
        return self.n >= self.min_samples

    def sigma_per_step(self) -> float:
        """Standard deviation of returns per `sample_interval_us`.

        Returns 0.0 if not enough samples yet.
        """
        n = self.n
        if n < 2:
            return 0.0
        mean = self._sum / n
        var = max(0.0, self._sumsq / n - mean * mean)
        return math.sqrt(var)

    def sigma_per_us(self) -> float:
        """Sigma normalised so that sigma * sqrt(dt_us) is stdev over dt_us."""
        s = self.sigma_per_step()
        if s == 0.0:
            return 0.0
        return s / math.sqrt(self.sample_interval)

    def variance_over(self, dt_us: float) -> float:
        """sigma^2 scaled to a horizon of `dt_us` microseconds."""
        s = self.sigma_per_step()
        if s == 0.0:
            return 0.0
        return (s * s) * (dt_us / self.sample_interval)

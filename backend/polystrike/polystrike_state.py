import math
from statistics import pstdev
from typing import List, Optional, Tuple


class PolyStrikeState:
    def __init__(self, candle_seconds: int, max_returns: int = 60):
        self.candle_seconds = candle_seconds
        self.max_returns = max_returns
        self.candle = None
        self.last_close: Optional[float] = None
        self.prev_ema5: Optional[float] = None
        self.ema5: Optional[float] = None
        self.returns: List[float] = []
        self.price_history: List[Tuple[float, float]] = []

    def _update_ema5(self, close_price: float) -> None:
        if self.ema5 is None:
            self.ema5 = close_price
            self.prev_ema5 = close_price
            return
        prev = self.ema5
        self.prev_ema5 = prev
        k = 2 / (5 + 1)
        self.ema5 = close_price * k + prev * (1 - k)

    def _append_return(self, close_price: float) -> None:
        if self.last_close and self.last_close > 0:
            value = math.log(close_price / self.last_close)
            self.returns.append(value)
            if len(self.returns) > self.max_returns:
                self.returns.pop(0)
        self.last_close = close_price

    def _update_price_history(self, price: float, ts: float, window_seconds: int = 30) -> None:
        self.price_history.append((ts, price))
        cutoff = ts - window_seconds
        while self.price_history and self.price_history[0][0] < cutoff:
            self.price_history.pop(0)

    def _momentum(self, ts: float, price: float) -> float:
        if not self.price_history:
            return 0.0
        base_price = self.price_history[0][1]
        return price - base_price

    def update(self, price: float, ts: float) -> float:
        self._update_price_history(price, ts)
        bucket = int(ts // self.candle_seconds) * self.candle_seconds
        if not self.candle or self.candle["start"] != bucket:
            if self.candle:
                close_price = self.candle["close"]
                self._append_return(close_price)
                self._update_ema5(close_price)
            self.candle = {
                "start": float(bucket),
                "open": price,
                "high": price,
                "low": price,
                "close": price,
            }
            return self._momentum(ts, price)
        self.candle["high"] = max(self.candle["high"], price)
        self.candle["low"] = min(self.candle["low"], price)
        self.candle["close"] = price
        return self._momentum(ts, price)

    def ema5_slope(self) -> Optional[float]:
        if self.prev_ema5 is None or self.ema5 is None or self.prev_ema5 == 0:
            return None
        return (self.ema5 - self.prev_ema5) / self.prev_ema5

    def sigma_15s(self) -> Optional[float]:
        if len(self.returns) < 2:
            return None
        return pstdev(self.returns)

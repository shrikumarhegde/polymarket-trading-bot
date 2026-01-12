from typing import Dict, Optional, Tuple


class TurboSignalState:
    def __init__(self, candle_interval: int):
        self.candle_interval = candle_interval
        self.price_history = []
        self.candle: Optional[Dict[str, float]] = None
        self.ema5: Optional[float] = None
        self.ema8: Optional[float] = None
        self.ema200: Optional[float] = None
        self.prev_ema5: Optional[float] = None
        self.prev_ema8: Optional[float] = None
        self.last_cross_dir: Optional[str] = None
        self.last_cross_ts: float = 0.0

    def _update_price_history(self, price: float, timestamp: float) -> None:
        self.price_history.append((timestamp, price))
        cutoff = timestamp - 30
        while self.price_history and self.price_history[0][0] < cutoff:
            self.price_history.pop(0)

    def _compute_momentum(self, price: float) -> float:
        if not self.price_history:
            return 0.0
        return price - self.price_history[0][1]

    def _update_ema(self, price: float) -> None:
        if self.ema5 is None:
            self.ema5 = price
            self.ema8 = price
            self.ema200 = price
            self.prev_ema5 = price
            self.prev_ema8 = price
            return

        prev_ema5 = self.ema5
        prev_ema8 = self.ema8
        prev_ema200 = self.ema200

        def update(prev: float, period: int) -> float:
            k = 2 / (period + 1)
            return price * k + prev * (1 - k)

        self.prev_ema5 = prev_ema5
        self.prev_ema8 = prev_ema8
        self.ema5 = update(prev_ema5, 5)
        self.ema8 = update(prev_ema8, 8)
        self.ema200 = update(prev_ema200, 200)

    def _update_candle(self, price: float, ts: float) -> bool:
        bucket_start = int(ts // self.candle_interval) * self.candle_interval
        if not self.candle:
            self.candle = {
                "start": float(bucket_start),
                "open": price,
                "high": price,
                "low": price,
                "close": price,
            }
            return False
        if self.candle["start"] != bucket_start:
            close_price = self.candle["close"]
            self._update_ema(close_price)
            self.candle = {
                "start": float(bucket_start),
                "open": price,
                "high": price,
                "low": price,
                "close": price,
            }
            return True
        self.candle["high"] = max(self.candle["high"], price)
        self.candle["low"] = min(self.candle["low"], price)
        self.candle["close"] = price
        return False

    def update(self, price: float, ts: float) -> Tuple[float, Optional[str]]:
        self._update_price_history(price, ts)
        momentum = self._compute_momentum(price)
        candle_closed = self._update_candle(price, ts)
        cross_dir = None
        if candle_closed and self.prev_ema5 is not None and self.prev_ema8 is not None:
            diff_prev = self.prev_ema5 - self.prev_ema8
            diff_now = (self.ema5 or 0.0) - (self.ema8 or 0.0)
            if diff_prev <= 0 < diff_now:
                cross_dir = "bullish"
            elif diff_prev >= 0 > diff_now:
                cross_dir = "bearish"
            if cross_dir:
                self.last_cross_dir = cross_dir
                self.last_cross_ts = ts
        return momentum, cross_dir

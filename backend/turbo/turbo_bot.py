import asyncio
import json
import logging
import os
import sys
import time
import typing
import websockets
from typing import Dict, List

if not hasattr(typing, "_ClassVar") and hasattr(typing, "ClassVar"):
    typing._ClassVar = typing.ClassVar

from config import Config
from market_mapper import MarketMapper, PolymarketContract
from .turbo_state import TurboSignalState
from .turbo_orders import execute_trade, init_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("TurboScalp")


class TurboScalpBot:
    def __init__(self, broadcast_func=None):
        Config.validate()
        self.market_mapper = MarketMapper(Config.GAMMA_API_URL)
        self.active_contracts: List[PolymarketContract] = []
        self.last_market_refresh = 0
        self.market_refresh_interval = 60 * 5
        self.broadcast_func = broadcast_func
        self.client_error = None
        self.last_markets_snapshot = None
        self.signal_state: Dict[str, TurboSignalState] = {}
        self.last_signal_ts: Dict[str, float] = {}
        self.candle_interval = int(os.getenv("SCALP_CANDLE_SECONDS", "15"))
        self.signal_interval = int(os.getenv("SCALP_SIGNAL_INTERVAL_SECONDS", "20"))
        self.cross_ttl = int(os.getenv("SCALP_CROSS_TTL_SECONDS", "30"))
        self.slope_pct = float(os.getenv("SCALP_SLOPE_PCT", "0.0001"))
        self.cross_gap_pct = float(os.getenv("SCALP_CROSS_GAP_PCT", "0.00005"))
        self.client, self.client_error = init_client()

    async def refresh_markets(self):
        logger.info("Refreshing active markets...")
        self.active_contracts = await self.market_mapper.fetch_active_markets(Config.ASSET_SYMBOLS)
        logger.info(f"Market refresh complete. {len(self.active_contracts)} contracts tracked.")
        self.last_market_refresh = time.time()
        snapshot = {
            "type": "markets",
            "data": {
                "entry_limit": Config.MAX_ENTRY_PRICE,
                "min_entry": Config.MIN_ENTRY_PRICE,
                "max_entry": Config.MAX_ENTRY_PRICE,
                "price_buffer": Config.PRICE_BUFFER,
                "momentum_window": Config.MOMENTUM_WINDOW_SECONDS,
                "markets": [
                    {
                        "asset": contract.asset_symbol,
                        "market": contract.question,
                        "market_slug": contract.market_slug,
                        "market_url": f"https://polymarket.com/event/{contract.market_slug}",
                        "window_start": contract.window_start_ts,
                        "window_end": contract.window_end_ts,
                        "order_min_size": contract.order_min_size,
                        "best_ask": contract.best_ask,
                    }
                    for contract in self.active_contracts
                ],
            },
        }
        self.last_markets_snapshot = snapshot
        if self.broadcast_func:
            await self.broadcast_func(snapshot)

    def _is_in_entry_window(self, contract: PolymarketContract, now_ts: float) -> bool:
        if now_ts < contract.window_start_ts - Config.ENTRY_OPEN_LEAD_SECONDS:
            return False
        if now_ts > contract.window_end_ts - Config.ENTRY_CLOSE_BUFFER_SECONDS:
            return False
        return True

    def _angle_ok(
        self,
        price: float,
        ema5: float,
        ema8: float,
        prev_ema5: float,
        prev_ema8: float,
        direction: str,
    ) -> bool:
        slope5 = ema5 - prev_ema5
        slope8 = ema8 - prev_ema8
        if direction == "bullish":
            return slope5 > 0 and slope8 > 0 and (abs(slope5) / price) >= self.slope_pct
        return slope5 < 0 and slope8 < 0 and (abs(slope5) / price) >= self.slope_pct

    async def _execute_trade(self, contract: PolymarketContract, current_price: float, momentum: float, outcome: str):
        await execute_trade(
            contract=contract,
            current_price=current_price,
            momentum=momentum,
            outcome=outcome,
            client=self.client,
            broadcast_func=self.broadcast_func,
        )

    async def on_price_update(self, asset_symbol: str, price: float, now_ts: float):
        state = self.signal_state.setdefault(asset_symbol, TurboSignalState(self.candle_interval))
        momentum, cross_dir = state.update(price, now_ts)
        ema5 = state.ema5
        ema8 = state.ema8
        ema200 = state.ema200
        prev_ema5 = state.prev_ema5
        prev_ema8 = state.prev_ema8
        if ema5 is None or ema8 is None or ema200 is None or prev_ema5 is None or prev_ema8 is None:
            return
        diff_now = ema5 - ema8

        if self.broadcast_func:
            await self.broadcast_func({
                "type": "tick",
                "data": {
                    "asset": asset_symbol,
                    "price": price,
                    "momentum": momentum,
                    "timestamp": now_ts,
                },
            })

        last_signal = self.last_signal_ts.get(asset_symbol, 0)
        if now_ts - last_signal < self.signal_interval:
            return

        if not state.last_cross_dir or now_ts - state.last_cross_ts > self.cross_ttl:
            return

        if state.last_cross_dir == "bullish" and price <= ema200:
            return
        if state.last_cross_dir == "bearish" and price >= ema200:
            return

        if abs(diff_now) / max(price, 1.0) < self.cross_gap_pct:
            return
        if not self._angle_ok(price, ema5, ema8, prev_ema5, prev_ema8, state.last_cross_dir):
            return

        now_ts = time.time()
        candidates = [
            contract
            for contract in self.active_contracts
            if contract.asset_symbol == asset_symbol and not contract.is_expired and self._is_in_entry_window(contract, now_ts)
        ]
        if not candidates:
            return

        contract = min(candidates, key=lambda item: item.window_end_ts)
        outcome = "Up" if state.last_cross_dir == "bullish" else "Down"
        await self._execute_trade(contract, price, momentum, outcome)
        self.last_signal_ts[asset_symbol] = now_ts

    async def run(self):
        await self.refresh_markets()

        streams = [
            f"{Config.BINANCE_SYMBOLS[symbol].lower()}@aggTrade"
            for symbol in Config.ASSET_SYMBOLS
            if symbol in Config.BINANCE_SYMBOLS
        ]
        if not streams:
            logger.error("No Binance symbols configured. Check ARB_ASSET_SYMBOLS.")
            return
        url = f"{Config.BINANCE_WS_BASE}{'/'.join(streams)}"
        logger.info(f"Connecting to Binance: {url}")

        async with websockets.connect(url) as ws:
            logger.info("Listening for prices (Turbo EMA 5/8/200)...")
            while True:
                if time.time() - self.last_market_refresh > self.market_refresh_interval:
                    await self.refresh_markets()

                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=5.0)
                except asyncio.TimeoutError:
                    continue

                data = json.loads(msg)
                payload = data["data"] if "data" in data else data
                price_str = payload.get("p")
                symbol = payload.get("s")
                trade_ts_ms = payload.get("T") or payload.get("E")
                if not price_str or not symbol:
                    continue
                asset_symbol = Config.BINANCE_SYMBOL_TO_ASSET.get(symbol.upper())
                if not asset_symbol:
                    continue
                price = float(price_str)
                if trade_ts_ms:
                    now_ts = float(trade_ts_ms) / 1000.0
                else:
                    now_ts = time.time()
                await self.on_price_update(asset_symbol, price, now_ts)


if __name__ == "__main__":
    bot = TurboScalpBot()
    try:
        asyncio.run(bot.run())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user.")
    except Exception as e:
        logger.error(f"Fatal error: {e}")

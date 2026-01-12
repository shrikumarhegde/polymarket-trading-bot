import asyncio
import json
import logging
import os
import sys
import time
import typing
from typing import Dict, List, Optional

import websockets

if not hasattr(typing, "_ClassVar") and hasattr(typing, "ClassVar"):
    typing._ClassVar = typing.ClassVar

from config import Config
from .polystrike_market import PolyStrikeMarket, PolyStrikeMarketMapper
from .polystrike_orders import init_client
from .polystrike_state import PolyStrikeState
from .polystrike_logic import PolyStrikeDecision

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("PolyStrike")


class PolyStrikeBot:
    def __init__(self, broadcast_func=None):
        Config.validate()
        self.market_mapper = PolyStrikeMarketMapper(Config.GAMMA_API_URL)
        self.active_markets: List[PolyStrikeMarket] = []
        self.last_market_refresh = 0.0
        self.market_refresh_interval = 60 * 5
        self.broadcast_func = broadcast_func
        self.client, self.client_error = init_client()
        self.states: Dict[str, PolyStrikeState] = {}
        self.last_eval_ts: Dict[str, float] = {}
        self.candle_seconds = int(os.getenv("POLYSTRIKE_CANDLE_SECONDS", "15"))
        self.eval_interval = int(os.getenv("POLYSTRIKE_EVAL_SECONDS", "15"))
        self.max_trade_usdc = float(os.getenv("POLYSTRIKE_MAX_TRADE_USDC", "50"))
        self.min_edge_limit = float(os.getenv("POLYSTRIKE_EDGE_LIMIT_MIN", "0.02"))
        self.max_edge_limit = float(os.getenv("POLYSTRIKE_EDGE_LIMIT_MAX", "0.05"))
        self.taker_edge = float(os.getenv("POLYSTRIKE_EDGE_TAKER", "0.10"))
        self.entry_prob_high = float(os.getenv("POLYSTRIKE_ENTRY_PROB_HIGH", "0.70"))
        self.entry_prob_low = float(os.getenv("POLYSTRIKE_ENTRY_PROB_LOW", "0.30"))
        self.neutral_prob_low = float(os.getenv("POLYSTRIKE_NEUTRAL_PROB_LOW", "0.40"))
        self.neutral_prob_high = float(os.getenv("POLYSTRIKE_NEUTRAL_PROB_HIGH", "0.60"))
        self.skip_log_seconds = float(os.getenv("POLYSTRIKE_SKIP_LOG_SECONDS", "30"))
        self.decision = PolyStrikeDecision(
            client=self.client,
            broadcast_func=self.broadcast_func,
            max_trade_usdc=self.max_trade_usdc,
            min_edge_limit=self.min_edge_limit,
            max_edge_limit=self.max_edge_limit,
            taker_edge=self.taker_edge,
            entry_prob_high=self.entry_prob_high,
            entry_prob_low=self.entry_prob_low,
            neutral_prob_low=self.neutral_prob_low,
            neutral_prob_high=self.neutral_prob_high,
            skip_log_seconds=self.skip_log_seconds,
        )

    async def refresh_markets(self):
        logger.info("Refreshing PolyStrike markets...")
        self.active_markets = await self.market_mapper.fetch_active_markets(Config.ASSET_SYMBOLS)
        self.last_market_refresh = time.time()
        snapshot = {
            "type": "markets",
            "data": {
                "entry_limit": Config.MAX_ENTRY_PRICE,
                "min_entry": Config.MIN_ENTRY_PRICE,
                "max_entry": Config.MAX_ENTRY_PRICE,
                "price_buffer": Config.PRICE_BUFFER,
                "momentum_window": Config.MOMENTUM_WINDOW_SECONDS,
                "entry_prob_high": self.entry_prob_high,
                "entry_prob_low": self.entry_prob_low,
                "neutral_prob_low": self.neutral_prob_low,
                "neutral_prob_high": self.neutral_prob_high,
                "taker_edge": self.taker_edge,
                "max_trade_usdc": self.max_trade_usdc,
                "markets": [
                    {
                        "asset": market.asset_symbol,
                        "market": market.question,
                        "market_slug": market.market_slug,
                        "market_url": f"https://polymarket.com/event/{market.market_slug}",
                        "window_start": market.window_start_ts,
                        "window_end": market.window_end_ts,
                        "order_min_size": market.order_min_size,
                        "best_ask": None,
                        "strike_price": market.strike_price,
                    }
                    for market in self.active_markets
                ],
            },
        }
        if self.broadcast_func:
            await self.broadcast_func(snapshot)

    def _select_market(self, asset_symbol: str) -> Optional[PolyStrikeMarket]:
        now_ts = time.time()
        candidates = [
            market
            for market in self.active_markets
            if market.asset_symbol == asset_symbol and not market.is_expired and market.window_end_ts > now_ts
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda item: item.window_end_ts)

    def _state_for_asset(self, asset_symbol: str) -> PolyStrikeState:
        state = self.states.get(asset_symbol)
        if not state:
            state = PolyStrikeState(self.candle_seconds)
            self.states[asset_symbol] = state
        return state

    def _should_eval(self, asset_symbol: str, now_ts: float) -> bool:
        last_ts = self.last_eval_ts.get(asset_symbol, 0.0)
        if now_ts - last_ts < self.eval_interval:
            return False
        self.last_eval_ts[asset_symbol] = now_ts
        return True

    async def _evaluate_market(self, market: PolyStrikeMarket, spot: float, now_ts: float, state: PolyStrikeState):
        await self.decision.evaluate_market(market, spot, now_ts, state)

    async def on_price_update(self, asset_symbol: str, price: float, now_ts: float):
        state = self._state_for_asset(asset_symbol)
        momentum = state.update(price, now_ts)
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
        if not self._should_eval(asset_symbol, now_ts):
            return
        market = self._select_market(asset_symbol)
        if not market:
            return
        await self._evaluate_market(market, price, now_ts, state)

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
        logger.info("Connecting to Binance: %s", url)

        async with websockets.connect(url) as ws:
            logger.info("Listening for PolyStrike ticks...")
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
                now_ts = float(trade_ts_ms) / 1000.0 if trade_ts_ms else time.time()
                await self.on_price_update(asset_symbol, price, now_ts)


if __name__ == "__main__":
    bot = PolyStrikeBot()
    try:
        asyncio.run(bot.run())
    except KeyboardInterrupt:
        logger.info("PolyStrike stopped by user.")
    except Exception as exc:
        logger.error("Fatal error: %s", exc)

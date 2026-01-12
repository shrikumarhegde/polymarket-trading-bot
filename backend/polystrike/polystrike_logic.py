import time
from typing import Dict, Optional

from config import Config
from .polystrike_engine import calculate_probability
from .polystrike_market import PolyStrikeMarket
from .polystrike_orders import (
    close_position,
    edge_for_no,
    edge_for_yes,
    get_best_prices,
    get_token_balance,
    has_open_orders,
    place_order,
    place_market_order,
    choose_order_size,
)
from .polystrike_state import PolyStrikeState


class PolyStrikeDecision:
    def __init__(
        self,
        client,
        broadcast_func,
        max_trade_usdc: float,
        min_edge_limit: float,
        max_edge_limit: float,
        taker_edge: float,
        entry_prob_high: float,
        entry_prob_low: float,
        neutral_prob_low: float,
        neutral_prob_high: float,
        skip_log_seconds: float,
    ):
        self.client = client
        self.broadcast_func = broadcast_func
        self.max_trade_usdc = max_trade_usdc
        self.min_edge_limit = min_edge_limit
        self.max_edge_limit = max_edge_limit
        self.taker_edge = taker_edge
        self.entry_prob_high = entry_prob_high
        self.entry_prob_low = entry_prob_low
        self.neutral_prob_low = neutral_prob_low
        self.neutral_prob_high = neutral_prob_high
        self.skip_log_seconds = skip_log_seconds
        self.entry_prob: Dict[str, float] = {}
        self.last_skip_log: Dict[str, float] = {}

    async def evaluate_market(
        self,
        market: PolyStrikeMarket,
        spot: float,
        now_ts: float,
        state: PolyStrikeState,
    ) -> None:
        if market.strike_price is None:
            return
        time_left = market.window_end_ts - now_ts
        sigma_15s = state.sigma_15s()
        if sigma_15s is None:
            return
        ema_slope = state.ema5_slope()
        prob_yes = calculate_probability(spot, market.strike_price, time_left, sigma_15s, ema_slope)
        prob_no = 1 - prob_yes

        if self.neutral_prob_low <= prob_yes <= self.neutral_prob_high:
            await self._log_skip(
                market.asset_symbol,
                prob_yes,
                now_ts,
                reason=f"neutral zone {self.neutral_prob_low:.2f}-{self.neutral_prob_high:.2f}",
            )
            return

        if self.entry_prob_low < prob_yes < self.entry_prob_high:
            await self._log_skip(
                market.asset_symbol,
                prob_yes,
                now_ts,
                reason=f"thresholds <{self.entry_prob_low:.2f} or >{self.entry_prob_high:.2f}",
            )
            return

        if not self.client and not Config.DRY_RUN:
            return

        price_yes, bid_yes = await get_best_prices(self.client, market.token_yes)
        price_no, bid_no = await get_best_prices(self.client, market.token_no)
        if price_yes is None or price_no is None:
            return

        if time_left < 120:
            await self._close_if_needed(market, bid_yes, bid_no)
            return

        await self._stop_loss_if_needed(market, prob_yes, prob_no, bid_yes, bid_no)

        edge_yes = edge_for_yes(prob_yes, price_yes)
        edge_no = edge_for_no(prob_yes, price_no)

        if prob_yes >= self.entry_prob_high and price_yes < (prob_yes - 0.05):
            await self._place_entry(
                market,
                market.token_yes,
                price_yes,
                edge_yes,
                prob_yes,
                outcome="Up",
            )
        elif prob_yes <= self.entry_prob_low and price_no < (0.95 - prob_yes):
            await self._place_entry(
                market,
                market.token_no,
                price_no,
                edge_no,
                prob_no,
                outcome="Down",
            )

    async def _place_entry(
        self,
        market: PolyStrikeMarket,
        token_id: str,
        best_ask: float,
        edge: float,
        entry_prob: float,
        outcome: str,
    ) -> None:
        if await has_open_orders(self.client, token_id):
            return
        order_size = choose_order_size(self.max_trade_usdc, best_ask, market.order_min_size)
        if order_size is None:
            return
        amount_usdc = order_size * best_ask
        order_price = best_ask
        if edge >= self.taker_edge:
            await place_market_order(self.client, token_id, amount_usdc, "BUY")
        elif self.min_edge_limit <= edge <= self.max_edge_limit:
            order_price = min(best_ask, entry_prob - 0.05)
            await place_order(self.client, token_id, "BUY", order_price, order_size)
        else:
            return
        self.entry_prob[token_id] = entry_prob
        if self.broadcast_func:
            await self.broadcast_func({
                "type": "signal",
                    "data": {
                        "market": market.question,
                        "market_slug": market.market_slug,
                        "asset": market.asset_symbol,
                        "outcome": outcome,
                        "price": best_ask,
                        "momentum": 0.0,
                        "entry_price": order_price,
                    "window_start": market.window_start_ts,
                    "window_end": market.window_end_ts,
                    "pnl_percent": edge * 100,
                    "timestamp": time.time(),
                    "mode": "DRY RUN" if Config.DRY_RUN else "LIVE",
                },
            })

    async def _log_skip(self, asset_symbol: str, prob_yes: float, now_ts: float, reason: str) -> None:
        last_ts = self.last_skip_log.get(asset_symbol, 0.0)
        if now_ts - last_ts < self.skip_log_seconds:
            return
        self.last_skip_log[asset_symbol] = now_ts
        if self.broadcast_func:
            await self.broadcast_func({
                "type": "log",
                "data": {
                    "level": "info",
                    "message": f"Skip {asset_symbol}: prob_yes={prob_yes:.3f} ({reason}).",
                },
            })
    async def _close_if_needed(
        self,
        market: PolyStrikeMarket,
        bid_yes: Optional[float],
        bid_no: Optional[float],
    ) -> None:
        yes_balance = await get_token_balance(self.client, market.token_yes)
        no_balance = await get_token_balance(self.client, market.token_no)
        await close_position(self.client, market, market.token_yes, yes_balance, bid_yes)
        await close_position(self.client, market, market.token_no, no_balance, bid_no)

    async def _stop_loss_if_needed(
        self,
        market: PolyStrikeMarket,
        prob_yes: float,
        prob_no: float,
        bid_yes: Optional[float],
        bid_no: Optional[float],
    ) -> None:
        yes_balance = await get_token_balance(self.client, market.token_yes)
        no_balance = await get_token_balance(self.client, market.token_no)
        if yes_balance > 0:
            entry = self.entry_prob.get(market.token_yes)
            if entry is not None and entry - prob_yes > 0.15:
                await close_position(self.client, market, market.token_yes, yes_balance, bid_yes)
        if no_balance > 0:
            entry = self.entry_prob.get(market.token_no)
            if entry is not None and entry - prob_no > 0.15:
                await close_position(self.client, market, market.token_no, no_balance, bid_no)

import asyncio
import logging
from typing import Dict, Optional, Tuple

from config import Config
from .polystrike_market import PolyStrikeMarket

try:
    from py_clob_client.client import ClobClient
    from py_clob_client.clob_types import (
        BalanceAllowanceParams,
        OpenOrderParams,
        OrderArgs,
        MarketOrderArgs,
        AssetType,
        OrderType,
    )
    from py_clob_client.order_builder.constants import BUY, SELL
    CLOB_CLIENT_AVAILABLE = True
except Exception as e:
    CLOB_CLIENT_AVAILABLE = False
    print(f"DEBUG: Failed to import py-clob-client: {e}")
    import traceback
    traceback.print_exc()
    class ClobClient: pass
    BUY = "BUY"
    SELL = "SELL"
    class OrderType:
        FOK = "FOK"
    class MarketOrderArgs: pass

logger = logging.getLogger("PolyStrikeOrders")


def init_client() -> Tuple[Optional[ClobClient], Optional[str]]:
    if not Config.DRY_RUN:
        if not CLOB_CLIENT_AVAILABLE:
            return None, "py-clob-client not installed"
        try:
            client = ClobClient(
                Config.CLOB_API_URL,
                key=Config.POLYGON_PRIVATE_KEY,
                chain_id=137,
                signature_type=Config.POLYMARKET_SIGNATURE_TYPE,
                funder=Config.POLYMARKET_FUNDER,
            )
            if Config.POLYMARKET_API_KEY:
                client.set_api_creds(
                    Config.POLYMARKET_API_KEY,
                    Config.POLYMARKET_API_SECRET,
                    Config.POLYMARKET_API_PASSPHRASE,
                )
            else:
                logger.info("🔑 No API Keys found in config. Auto-generating from Private Key...")
                creds = client.derive_api_key()
                client.set_api_creds(creds)
                logger.info("🔐 Client authenticated successfully.")
            return client, None
        except Exception as exc:
            return None, str(exc)
    return None, None


async def _run_blocking(func, *args):
    return await asyncio.to_thread(func, *args)


async def get_best_prices(client: ClobClient, token_id: str) -> Tuple[Optional[float], Optional[float]]:
    if not client:
        return None, None
    try:
        ask = await _run_blocking(client.get_price, token_id, "BUY")
        bid = await _run_blocking(client.get_price, token_id, "SELL")
        return float(ask.get("price", 0)) if ask else None, float(bid.get("price", 0)) if bid else None
    except Exception as exc:
        logger.warning("Price fetch failed for %s: %s", token_id, exc)
        return None, None


async def get_token_balance(client: ClobClient, token_id: str) -> float:
    if not client:
        return 0.0
    params = BalanceAllowanceParams(asset_type=AssetType.CONDITIONAL, token_id=token_id)
    try:
        result = await _run_blocking(client.get_balance_allowance, params)
        return float(result.get("balance", 0))
    except Exception as exc:
        logger.warning("Balance fetch failed for %s: %s", token_id, exc)
        return 0.0


async def has_open_orders(client: ClobClient, token_id: str) -> bool:
    if not client:
        return False
    try:
        orders = await _run_blocking(client.get_orders, OpenOrderParams())
    except Exception as exc:
        logger.warning("Open orders fetch failed: %s", exc)
        return False
    for order in orders or []:
        if str(order.get("asset_id")) == str(token_id):
            return True
    return False


async def place_order(
    client: ClobClient,
    token_id: str,
    side: str,
    price: float,
    size: float,
) -> None:
    if Config.DRY_RUN:
        logger.info("[DRY RUN] %s %s size=%.4f price=%.4f", side, token_id, size, price)
        return
    if not client:
        logger.error("Client unavailable for live order.")
        return
    try:
        order_args = OrderArgs(token_id=token_id, price=price, side=side, size=size)
        resp = await _run_blocking(client.create_and_post_order, order_args)
        logger.info("Order placed: %s", resp)
    except Exception as exc:
        logger.error("Order failed: %s", exc)


async def place_market_order(
    client: ClobClient,
    token_id: str,
    amount_usdc: float,
    side: str,
) -> None:
    if Config.DRY_RUN:
        logger.info("[DRY RUN] MARKET %s %s amount=%.4f", side, token_id, amount_usdc)
        return
    if not client:
        logger.error("Client unavailable for market order.")
        return
    try:
        market_args = MarketOrderArgs(
            token_id=token_id,
            amount=amount_usdc,
            side=side,
            order_type=OrderType.FOK,
        )
        resp = await _run_blocking(client.create_market_order, market_args)
        await _run_blocking(client.post_order, resp, OrderType.FOK)
        logger.info("Market order placed: %s", resp)
    except Exception as exc:
        logger.error("Market order failed: %s", exc)


def choose_order_size(
    max_usdc: float,
    price: float,
    min_size: float,
) -> Optional[float]:
    if price <= 0:
        return None
    max_size = max_usdc / price
    if min_size > 0 and max_size < min_size:
        return None
    return max(max_size, min_size) if min_size > 0 else max_size


def edge_for_yes(prob_yes: float, price_yes: float) -> float:
    return prob_yes - price_yes


def edge_for_no(prob_yes: float, price_no: float) -> float:
    return (1 - prob_yes) - price_no


async def close_position(
    client: ClobClient,
    market: PolyStrikeMarket,
    token_id: str,
    size: float,
    best_bid: Optional[float],
) -> None:
    if size <= 0 or best_bid is None:
        return
    await place_order(client, token_id, SELL, best_bid, size)

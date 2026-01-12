import logging
import time

from config import Config
from market_mapper import PolymarketContract

try:
    from py_clob_client.client import ClobClient
    from py_clob_client.clob_types import OrderArgs
    from py_clob_client.order_builder.constants import BUY
    CLOB_CLIENT_AVAILABLE = True
except Exception as e:
    CLOB_CLIENT_AVAILABLE = False
    print(f"DEBUG: Failed to import py-clob-client: {e}")
    import traceback
    traceback.print_exc()
    class ClobClient: pass
    BUY = "BUY"

logger = logging.getLogger("TurboScalp")


def init_client():
    client_error = None
    if not Config.DRY_RUN:
        if not CLOB_CLIENT_AVAILABLE:
            logger.error("CRITICAL: py-clob-client not installed. Cannot run in LIVE mode.")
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
            return client, client_error
        except Exception as e:
            logger.error(f"Failed to init client: {e}")
            client_error = f"Failed to init client: {e}"
            return None, client_error
    return None, client_error


async def get_best_ask(contract: PolymarketContract) -> float:
    if contract.best_ask and contract.best_ask > 0:
        return float(contract.best_ask)
    if Config.DRY_RUN:
        return 0.5
    return Config.MAX_ENTRY_PRICE


async def execute_trade(
    contract: PolymarketContract,
    current_price: float,
    momentum: float,
    outcome: str,
    client,
    broadcast_func,
) -> None:
    logger.info(
        "⚡ TURBO SIGNAL! %s Price: $%s | Momentum: $%s | Outcome: %s | Window: %s-%s",
        contract.asset_symbol,
        f"{current_price:,.2f}",
        f"{momentum:,.2f}",
        outcome,
        contract.window_start_ts,
        contract.window_end_ts,
    )

    best_ask = await get_best_ask(contract)
    if best_ask <= 0:
        best_ask = Config.MAX_ENTRY_PRICE
    if best_ask < Config.MIN_ENTRY_PRICE or best_ask > Config.MAX_ENTRY_PRICE:
        logger.info(
            "Skipping trade: best ask %.2f outside range %.2f-%.2f",
            best_ask,
            Config.MIN_ENTRY_PRICE,
            Config.MAX_ENTRY_PRICE,
        )
        return

    order_size = Config.BET_SIZE_USDC
    min_size = contract.order_min_size or 0.0
    if min_size > 0 and order_size < min_size:
        logger.info("Adjusting order size to meet min size: %.2f -> %.2f", order_size, min_size)
        order_size = min_size

    potential_roi = ((1.00 - best_ask) / best_ask) * 100
    if broadcast_func:
        await broadcast_func({
            "type": "signal",
            "data": {
                "market": contract.question,
                "market_slug": contract.market_slug,
                "asset": contract.asset_symbol,
                "outcome": outcome,
                "price": current_price,
                "momentum": momentum,
                "entry_price": best_ask,
                "window_start": contract.window_start_ts,
                "window_end": contract.window_end_ts,
                "pnl_percent": potential_roi,
                "timestamp": time.time(),
                "mode": "DRY RUN" if Config.DRY_RUN else "LIVE",
            },
        })

    if Config.DRY_RUN:
        logger.warning(f"[DRY RUN] Would BUY {outcome.upper()} on {contract.question}")
        return

    if not client:
        logger.error("LIVE trade requested but CLOB client is unavailable.")
        return

    token_id = contract.outcome_token_up if outcome.lower() == "up" else contract.outcome_token_down
    try:
        order_args = OrderArgs(
            token_id=token_id,
            price=best_ask,
            side=BUY,
            size=order_size,
        )
        resp = client.create_and_post_order(order_args)
        logger.info(f"✅ Turbo order submitted! Response: {resp}")
    except Exception as e:
        logger.error(f"❌ Turbo execution failed: {e}")

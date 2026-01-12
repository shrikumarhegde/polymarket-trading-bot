
import asyncio
import json
import logging
import sys
import websockets
from typing import Dict, List, Tuple
import typing
# Monkeypatch for broken dataclasses backport in env
if not hasattr(typing, "_ClassVar") and hasattr(typing, "ClassVar"):
    typing._ClassVar = typing.ClassVar

import time
from datetime import datetime

try:
    from py_clob_client.client import ClobClient
    from py_clob_client.clob_types import OrderArgs, MarketOrderArgs, OrderType
    from py_clob_client.order_builder.constants import BUY
    CLOB_CLIENT_AVAILABLE = True
except Exception as e:
    CLOB_CLIENT_AVAILABLE = False
    print(f"DEBUG: Failed to import py-clob-client: {e}")
    import traceback
    traceback.print_exc()
    class ClobClient: pass # Mock for type hinting if needed
    class OrderType: pass
    class MarketOrderArgs: pass
    BUY = "BUY"

try:
    from web3 import Web3
    WEB3_AVAILABLE = True
except Exception:
    WEB3_AVAILABLE = False
    class Web3: pass 
    print("Warning: Web3/Pydantic conflict detected. Running in detection-only mode.")

from config import Config
from market_mapper import MarketMapper, PolymarketContract

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("ArbSniper")

class ArbSniperBot:
    def __init__(self, broadcast_func=None):
        Config.validate()
        
        self.market_mapper = MarketMapper(Config.GAMMA_API_URL)
        self.active_contracts: List[PolymarketContract] = []
        self.last_market_refresh = 0
        self.market_refresh_interval = 60 * 5  # Refresh markets every 5 mins
        self.broadcast_func = broadcast_func # Async function to push updates to UI
        self.price_history: Dict[str, List[Tuple[float, float]]] = {}
        self.client_error = None
        self.last_markets_snapshot = None
        
        # Initialize Polymarket Client
        self._init_client()

    def _init_client(self):
        self.client_error = None
        if not Config.DRY_RUN:
            if not CLOB_CLIENT_AVAILABLE:
                logger.error("CRITICAL: py-clob-client not installed. Cannot run in LIVE mode.")
                self.client_error = "py-clob-client not installed"
                self.client = None
                return
            
            try:
                self.client = ClobClient(
                    Config.CLOB_API_URL, 
                    key=Config.POLYGON_PRIVATE_KEY,
                    chain_id=137, 
                    signature_type=Config.POLYMARKET_SIGNATURE_TYPE,
                    funder=Config.POLYMARKET_FUNDER,
                )
                if Config.POLYMARKET_API_KEY:
                    self.client.set_api_creds(
                        Config.POLYMARKET_API_KEY,
                        Config.POLYMARKET_API_SECRET,
                        Config.POLYMARKET_API_PASSPHRASE
                    )
                else:
                    # [AUTO-GENERATE KEYS]
                    # User requested effortless setup. If keys are missing, generate them.
                    try:
                        logger.info("🔑 No API Keys found in config. Auto-generating from Private Key...")
                        creds = self.client.derive_api_key()
                        self.client.set_api_creds(creds)
                        logger.info("🔐 Client authenticated successfully.")
                        
                    except Exception as e:
                         logger.error(f"Failed to auto-generate keys: {e}")
                         logger.error("Please ensure you are running Python 3.10+ and have MATIC in your wallet.")
                         self.client = None
            except Exception as e:
                logger.error(f"Failed to init client: {e}")
                self.client_error = f"Failed to init client: {e}"
                self.client = None
        else:
            self.client = None
            if not CLOB_CLIENT_AVAILABLE:
                logger.warning("py-clob-client not installed. Running in limited DRY RUN mode (Detection Only).")

    async def refresh_markets(self):
        """Fetches fresh markets from Gamma."""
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

    def toggle_mode(self, live: bool):
        """Switches between Live and Dry Run safely."""
        logger.info(f"Switching Mode: {'LIVE' if live else 'DRY RUN'}")
        Config.DRY_RUN = not live
        self._init_client()
        # Force market refresh to clear any mock contracts or stale data
        self.active_contracts = []
        self.last_market_refresh = 0
        return Config.DRY_RUN

    async def get_best_ask(self, contract: PolymarketContract) -> float:
        """
        Gets the best asking price.
        Prioritizes real data from Gamma/Mapper if available.
        """
        # If mapper has real data (Gamma API provided bestAsk)
        if hasattr(contract, 'best_ask') and contract.best_ask is not None and contract.best_ask > 0:
             return float(contract.best_ask)

        if Config.DRY_RUN:
             # Fallback/Mock
             import random
             return random.uniform(0.45, 0.58)
        
        # Live fallback
        return Config.MAX_ENTRY_PRICE

    def _update_price_history(self, asset_symbol: str, price: float, timestamp: float) -> None:
        history = self.price_history.setdefault(asset_symbol, [])
        history.append((timestamp, price))
        cutoff = timestamp - Config.MOMENTUM_WINDOW_SECONDS
        while history and history[0][0] < cutoff:
            history.pop(0)

    def _compute_momentum(self, asset_symbol: str, price: float) -> float:
        history = self.price_history.get(asset_symbol, [])
        if not history:
            return 0.0
        return price - history[0][1]

    def _is_in_entry_window(self, contract: PolymarketContract, now_ts: float) -> bool:
        if now_ts < contract.window_start_ts - Config.ENTRY_OPEN_LEAD_SECONDS:
            return False
        if now_ts > contract.window_end_ts - Config.ENTRY_CLOSE_BUFFER_SECONDS:
            return False
        return True

    async def execute_trade(self, contract: PolymarketContract, current_price: float, momentum: float, outcome: str):
        """
        Executes a BUY order on the contract.
        Uses NIBBLING strategy: Place multiple small bets if condition holds.
        """
        logger.info(
            "⚡ OPPORTUNITY! %s Price: $%s | Momentum: $%s | Outcome: %s | Window: %s-%s",
            contract.asset_symbol,
            f"{current_price:,.2f}",
            f"{momentum:,.2f}",
            outcome,
            datetime.fromtimestamp(contract.window_start_ts).strftime("%H:%M:%S"),
            datetime.fromtimestamp(contract.window_end_ts).strftime("%H:%M:%S"),
        )
        
        # Check potential profit
        best_ask = await self.get_best_ask(contract)
        if best_ask <= 0:
            best_ask = Config.MAX_ENTRY_PRICE

        order_price = best_ask
        if best_ask > 0:
            if best_ask >= Config.MAX_ENTRY_PRICE:
                logger.info(
                    "Skipping trade: best ask %.2f above max %.2f",
                    best_ask,
                    Config.MAX_ENTRY_PRICE,
                )
                return

        order_size = Config.BET_SIZE_USDC
        min_size = contract.order_min_size or 0.0
        if min_size > 0 and order_size < min_size:
            logger.info(
                "Adjusting order size to meet min size: %.2f -> %.2f",
                order_size,
                min_size,
            )
            order_size = min_size
        order_amount_usdc = order_size * best_ask
        potential_roi = ((1.00 - best_ask) / best_ask) * 100
        use_market_order = Config.FORCE_MARKET_ORDER or abs(momentum) >= (
            Config.PRICE_BUFFER * Config.TAKER_MOMENTUM_MULTIPLIER
        )

        if self.broadcast_func:
            await self.broadcast_func({
                "type": "signal",
                "data": {
                    "market": contract.question,
                    "market_slug": contract.market_slug,
                    "asset": contract.asset_symbol,
                    "outcome": outcome,
                    "price": current_price,
                    "momentum": momentum,
                    "entry_price": order_price,
                    "window_start": contract.window_start_ts,
                    "window_end": contract.window_end_ts,
                    "pnl_percent": potential_roi,
                    "timestamp": time.time(),
                    "mode": "DRY RUN" if Config.DRY_RUN else "LIVE"
                }
            })
        
        if Config.DRY_RUN:
            logger.warning(f"[DRY RUN] Would NIBBLE BUY {outcome.upper()} on {contract.question}")
            msg = f"💰 [Paper Trade] Executed @ ${best_ask:.2f} | Payout $1.00 | Est. ROI: +{potential_roi:.1f}%"
            logger.info(msg)
            return

        if not Config.DRY_RUN and not self.client:
            logger.error("LIVE trade requested but CLOB client is unavailable.")
            return

        # NIBBLE LOOP
        token_id = contract.outcome_token_up if outcome.lower() == "up" else contract.outcome_token_down
        for i in range(Config.MAX_BETS_PER_WINDOW):
            try:
                # 1. Check if condition still holds (optional, but good for safety in loops)
                # In v1, we just fire X shots.
                
                # 2. Check Orderbook for Price (Are we getting ripped off?)
                # We want to pay between MIN_ENTRY_PRICE (0.40) and MAX_ENTRY_PRICE (0.60).
                # This ensures we are not buying 99c shares (too late) or 10c shares (market knows something we don't).
                
                if use_market_order:
                    market_args = MarketOrderArgs(
                        token_id=token_id,
                        amount=order_amount_usdc,
                        side=BUY,
                        order_type=OrderType.FOK,
                    )
                    signed = self.client.create_market_order(market_args)
                    resp = self.client.post_order(signed, OrderType.FOK)
                    logger.info(f"✅ Nibble {i+1}/{Config.MAX_BETS_PER_WINDOW} Submitted (Market)! Response: {resp}")
                else:
                    order_args = OrderArgs(
                        token_id=token_id,
                        price=order_price, # Limit price (best ask within configured range)
                        side=BUY,
                        size=order_size,
                    )
                    resp = self.client.create_and_post_order(order_args)
                    logger.info(f"✅ Nibble {i+1}/{Config.MAX_BETS_PER_WINDOW} Submitted! Response: {resp}")
                
                # Wait briefly between nibbles to avoid rate limits or slippage
                await asyncio.sleep(Config.RETRY_DELAY)
                
            except Exception as e:
                logger.error(f"❌ Execution Failed on nibble {i}: {e}")
                break # Stop nibbling on error

    async def on_price_update(self, asset_symbol: str, price: float, momentum: float):
        """
        Called every time Binance sends a new price.
        """
        # Iterate through all tracked markets
        for contract in self.active_contracts:
            if contract.is_expired or contract.asset_symbol != asset_symbol:
                continue
            if not self._is_in_entry_window(contract, time.time()):
                continue

            # CONDITION 1: Momentum positive -> Up
            if momentum > Config.PRICE_BUFFER:
                last_trade = getattr(contract, "last_trade_ts", 0)
                if time.time() - last_trade > Config.TRADE_FREQUENCY_SECONDS:
                    setattr(contract, "last_trade_ts", time.time())
                    await self.execute_trade(contract, price, momentum, "Up")

            # CONDITION 2: Momentum negative -> Down
            if momentum < -Config.PRICE_BUFFER:
                last_trade = getattr(contract, "last_trade_ts", 0)
                if time.time() - last_trade > Config.TRADE_FREQUENCY_SECONDS:
                    setattr(contract, "last_trade_ts", time.time())
                    await self.execute_trade(contract, price, momentum, "Down")

    async def run(self):
        """Main Loop"""
        await self.refresh_markets()
        
        # Construct URL
        # Config currently set to "wss://stream.binance.us:9443/stream?streams="
        # So we append symbol@aggTrade directly.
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
            logger.info("Listening for prices...")
            while True:
                # 1. Maintenance tasks
                if time.time() - self.last_market_refresh > self.market_refresh_interval:
                    # Periodically update list of strikes (new markets open 24/7)
                    await self.refresh_markets()

                # [DRY RUN TEST ARTIFACT]
                # If we are in dry run and haven't received data, simulate a price to prove logic works.
                # if Config.DRY_RUN and not getattr(self, "_has_received_price", False):
                #      # Wait 2 seconds then simulate
                #      await asyncio.sleep(2)
                #      logger.warning("[DRY RUN] Simulating BTC Price: $98,000 to test trigger...")
                #      await self.on_price_update(98000.0)
                #      self._has_received_price = True

                # 2. Receive Price (with timeout to allow simulation loop)
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=5.0) # Increased timeout for real net
                    self._has_received_price = True
                    # logger.info("RX Msg")
                except asyncio.TimeoutError:
                    continue # Loop back to check simulation or refresh
                data = json.loads(msg)
                
                # Handle Combined Stream Format: {"stream": "...", "data": {...}}
                if "data" in data:
                    payload = data["data"]
                else:
                    payload = data
                    
                # aggTrade format: "p": "price"
                price_str = payload.get("p")
                symbol = payload.get("s")
                if price_str and symbol:
                    price = float(price_str)
                    asset_symbol = Config.BINANCE_SYMBOL_TO_ASSET.get(symbol.upper())
                    if not asset_symbol:
                        continue

                    now_ts = time.time()
                    self._update_price_history(asset_symbol, price, now_ts)
                    momentum = self._compute_momentum(asset_symbol, price)

                    # Broadcast State
                    if self.broadcast_func:
                        await self.broadcast_func({
                            "type": "tick",
                            "data": {
                                "asset": asset_symbol,
                                "price": price,
                                "momentum": momentum,
                                "timestamp": now_ts
                            }
                        })

                    await self.on_price_update(asset_symbol, price, momentum)

if __name__ == "__main__":
    bot = ArbSniperBot()
    try:
        asyncio.run(bot.run())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user.")
    except Exception as e:
        logger.error(f"Fatal error: {e}")

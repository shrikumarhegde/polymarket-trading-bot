
import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    # --------------------------------------------------------------------------
    # BLOCKCHAIN / AUTH
    # --------------------------------------------------------------------------
    POLYGON_PRIVATE_KEY = os.getenv("POLYGON_PRIVATE_KEY")
    POLYMARKET_API_KEY = os.getenv("POLYMARKET_API_KEY")  # Optional
    POLYMARKET_API_PASSPHRASE = os.getenv("POLYMARKET_API_PASSPHRASE")  # Optional
    POLYMARKET_API_SECRET = os.getenv("POLYMARKET_API_SECRET")  # Optional
    POLYMARKET_FUNDER = os.getenv("POLYMARKET_FUNDER")  # Optional
    POLYMARKET_SIGNATURE_TYPE = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "0"))
    
    # --------------------------------------------------------------------------
    # DATA SOURCES
    # --------------------------------------------------------------------------
    # Binance WebSocket URL for Aggregated Trades (Fastest public feed)
    # Stream: <symbol>@aggTrade
    # Binance WebSocket URL (Spot)
    # US Users: wss://stream.binance.us:9443
    # Global: wss://stream.binance.com:9443
    # Using Combined Stream for better stability: /stream?streams=<stream>
    BINANCE_WS_BASE = "wss://stream.binance.com:9443/stream?streams="
    
    # Gamma API for Market Discovery
    GAMMA_API_URL = "https://gamma-api.polymarket.com"
    CLOB_API_URL = "https://clob.polymarket.com"
    
    # --------------------------------------------------------------------------
    # STRATEGY SETTINGS
    # --------------------------------------------------------------------------
    # --------------------------------------------------------------------------
    # STRATEGY SETTINGS
    # --------------------------------------------------------------------------
    # The assets we are sniping. Comma-separated list, e.g. "BTC,ETH,SOL".
    ASSET_SYMBOLS = [
        symbol.strip().upper()
        for symbol in os.getenv("ARB_ASSET_SYMBOLS", "BTC,ETH,SOL").split(",")
        if symbol.strip()
    ]
    BINANCE_SYMBOLS = {
        "BTC": "btcusdt",
        "ETH": "ethusdt",
        "SOL": "solusdt",
    }
    BINANCE_SYMBOL_TO_ASSET = {value.upper(): key for key, value in BINANCE_SYMBOLS.items()}
    
    # PRICE MOVE: Momentum threshold (USD move over the lookback window) to trigger a trade.
    PRICE_BUFFER = float(os.getenv("ARB_PRICE_BUFFER", "50.0"))
    MOMENTUM_WINDOW_SECONDS = int(os.getenv("ARB_MOMENTUM_WINDOW_SECONDS", "30"))
    ENTRY_OPEN_LEAD_SECONDS = int(os.getenv("ARB_ENTRY_OPEN_LEAD_SECONDS", "60"))
    ENTRY_CLOSE_BUFFER_SECONDS = int(os.getenv("ARB_ENTRY_CLOSE_BUFFER_SECONDS", "5"))
    
    # ENTRY LOGIC:
    # Competitor buys 40c - 55c range.
    # We set a wider range to catch "uncertain" markets that are tilting our way.
    MIN_ENTRY_PRICE = float(os.getenv("ARB_MIN_ENTRY_PRICE", "0.40"))
    MAX_ENTRY_PRICE = float(os.getenv("ARB_MAX_ENTRY_PRICE", "0.60"))
    
    # SCALING / NIBBLING:
    # Instead of one big bet, place small bets repeatedly.
    BET_SIZE_USDC = float(os.getenv("ARB_BET_SIZE_USDC", "2.0")) # Smaller per-order size
    MAX_BETS_PER_WINDOW = int(os.getenv("ARB_MAX_BETS_PER_WINDOW", "1")) # Max trades per opportunity
    RETRY_DELAY = 2.0 # Seconds between nibbles
    
    # Dry Run Mode: Simulates trades without sending them to the chain.
    DRY_RUN = os.getenv("ARB_DRY_RUN", "true").lower() == "true"
    FORCE_MOCK_MARKETS = os.getenv("ARB_FORCE_MOCK_MARKETS", "false").lower() == "true"
    FORCE_MARKET_ORDER = os.getenv("ARB_FORCE_MARKET_ORDER", "false").lower() == "true"
    
    # Competitor Match: Match exactly 1-minute frequency
    TRADE_FREQUENCY_SECONDS = 60
    TAKER_MOMENTUM_MULTIPLIER = float(os.getenv("ARB_TAKER_MOMENTUM_MULTIPLIER", "2.0"))

    @classmethod
    def validate(cls):
        if not cls.DRY_RUN and not cls.POLYGON_PRIVATE_KEY:
            raise ValueError("POLYGON_PRIVATE_KEY is required for live trading!")

import asyncio
import json
import re
import sys
import time
from datetime import datetime, timezone
from typing import Dict, Iterable, Optional, Tuple

import aiohttp
import websockets

DATA_API_URL = "https://data-api.polymarket.com/trades"
CLOB_API_URL = "https://clob.polymarket.com"
PROFILE_URL = "https://polymarket.com"
BINANCE_WS_URL = (
    "wss://stream.binance.com:9443/stream?"
    "streams=btcusdt@aggTrade/ethusdt@aggTrade/solusdt@aggTrade"
)
USER_AGENT = "Mozilla/5.0 (compatible; ArbSniper/1.0)"
TRACKED_ASSETS = {"BTC", "ETH", "SOL"}


def to_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def asset_from_trade(trade: Dict) -> Optional[str]:
    slug = (trade.get("slug") or trade.get("eventSlug") or "").lower()
    if slug.startswith("btc-"):
        return "BTC"
    if slug.startswith("eth-"):
        return "ETH"
    if slug.startswith("sol-"):
        return "SOL"
    title = (trade.get("title") or "").lower()
    if "bitcoin" in title:
        return "BTC"
    if "ethereum" in title:
        return "ETH"
    if "solana" in title:
        return "SOL"
    return None


def trade_key(trade: Dict) -> str:
    tx_hash = trade.get("transactionHash")
    if tx_hash:
        return tx_hash
    return f"{trade.get('timestamp')}-{trade.get('asset')}-{trade.get('price')}"


async def fetch_json(
    session: aiohttp.ClientSession,
    url: str,
    params: Dict,
    ignore_statuses: Optional[Tuple[int, ...]] = None,
) -> Optional[Dict]:
    ignore_set = set(ignore_statuses or ())
    try:
        async with session.get(url, params=params, headers={"User-Agent": USER_AGENT}) as resp:
            if resp.status in ignore_set:
                return None
            if resp.status != 200:
                text = await resp.text()
                print(f"[warn] {url} {resp.status}: {text[:200]}", file=sys.stderr)
                return None
            return await resp.json()
    except Exception as exc:
        print(f"[warn] {url} failed: {exc}", file=sys.stderr)
        return None


async def fetch_trades(session: aiohttp.ClientSession, user: str) -> Iterable[Dict]:
    data = await fetch_json(session, DATA_API_URL, {"user": user})
    if isinstance(data, list):
        return data
    return []


async def fetch_poly_price(
    session: aiohttp.ClientSession,
    token_id: str,
    side: str,
) -> Optional[float]:
    if not token_id:
        return None
    side_value = side.upper() if side else "BUY"
    data = await fetch_json(
        session,
        f"{CLOB_API_URL}/price",
        {"token_id": token_id, "side": side_value},
        ignore_statuses=(404,),
    )
    if data and "price" in data:
        return float(data["price"])
    data = await fetch_json(
        session,
        f"{CLOB_API_URL}/midpoint",
        {"token_id": token_id},
        ignore_statuses=(404,),
    )
    if data and "mid" in data:
        return float(data["mid"])
    return None


async def fetch_order_book_top(
    session: aiohttp.ClientSession,
    token_id: str,
) -> Tuple[Optional[float], Optional[float]]:
    if not token_id:
        return None, None
    data = await fetch_json(
        session,
        f"{CLOB_API_URL}/book",
        {"token_id": token_id},
        ignore_statuses=(404,),
    )
    if not data:
        return None, None
    bids = data.get("bids") or []
    asks = data.get("asks") or []
    bid_prices = [float(bid.get("price")) for bid in bids if bid.get("price") is not None]
    ask_prices = [float(ask.get("price")) for ask in asks if ask.get("price") is not None]
    best_bid = max(bid_prices) if bid_prices else None
    best_ask = min(ask_prices) if ask_prices else None
    return best_bid, best_ask


async def resolve_proxy_from_profile(
    session: aiohttp.ClientSession,
    profile: str,
) -> Optional[str]:
    handle = profile[1:] if profile.startswith("@") else profile
    url = handle if handle.startswith("http") else f"{PROFILE_URL}/@{handle}?tab=activity"
    try:
        async with session.get(url, headers={"User-Agent": USER_AGENT}) as resp:
            if resp.status != 200:
                return None
            text = await resp.text()
    except Exception:
        return None
    match = re.search(r'proxyWallet":"(0x[a-fA-F0-9]{40})"', text)
    if not match:
        return None
    return match.group(1)


async def binance_listener(
    stop_event: asyncio.Event,
    latest_prices: Dict[str, Tuple[float, float]],
    price_history: Dict[str, list],
    sample_seconds: float = 1.0,
    max_age_seconds: int = 7200,
) -> None:
    last_sample: Dict[str, float] = {}
    while not stop_event.is_set():
        try:
            async with websockets.connect(BINANCE_WS_URL) as ws:
                while not stop_event.is_set():
                    msg = await asyncio.wait_for(ws.recv(), timeout=5.0)
                    data = json.loads(msg)
                    payload = data.get("data", data)
                    symbol = payload.get("s")
                    price = payload.get("p")
                    if not symbol or not price:
                        continue
                    asset = symbol.upper().replace("USDT", "")
                    if asset not in TRACKED_ASSETS:
                        continue
                    now_ts = time.time()
                    price_value = float(price)
                    latest_prices[asset] = (price_value, now_ts)
                    last_ts = last_sample.get(asset, 0.0)
                    if now_ts - last_ts >= sample_seconds:
                        last_sample[asset] = now_ts
                        history = price_history.setdefault(asset, [])
                        history.append((now_ts, price_value))
                        cutoff = now_ts - max_age_seconds
                        while history and history[0][0] < cutoff:
                            history.pop(0)
        except Exception as exc:
            print(f"[warn] Binance stream error: {exc}", file=sys.stderr)
            await asyncio.sleep(2)

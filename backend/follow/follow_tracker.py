import asyncio
import csv
import json
import re
import sys
import time
from typing import Dict, Optional, Tuple

import aiohttp
import websockets

from .follow_sources import (
    asset_from_trade,
    binance_listener,
    fetch_order_book_top,
    fetch_poly_price,
    fetch_trades,
    resolve_proxy_from_profile,
    to_iso,
    trade_key,
)


async def _broadcast(state: Dict, payload: Dict) -> None:
    clients = state["clients"]
    if not clients:
        return
    message = json.dumps(payload)
    dead = []
    for ws in clients:
        try:
            await ws.send(message)
        except Exception:
            dead.append(ws)
    for ws in dead:
        clients.discard(ws)


async def _ws_handler(websocket, state: Dict, *_args) -> None:
    state["clients"].add(websocket)
    status = state.get("status")
    if status:
        await websocket.send(json.dumps({"type": "status", "data": status}))
    try:
        await websocket.wait_closed()
    finally:
        state["clients"].discard(websocket)


async def _run_ws_server(
    stop_event: asyncio.Event,
    host: str,
    port: int,
    state: Dict,
) -> None:
    async with websockets.serve(lambda ws, *args: _ws_handler(ws, state, *args), host, port):
        await stop_event.wait()


def _price_at_or_before(history: list, target_ts: float) -> Optional[float]:
    if not history:
        return None
    for ts, price in reversed(history):
        if ts <= target_ts:
            return price
    return history[0][1] if history else None


def _momentum_at(history: list, target_ts: float, window_seconds: int) -> Optional[float]:
    latest = _price_at_or_before(history, target_ts)
    earlier = _price_at_or_before(history, target_ts - window_seconds)
    if latest is None or earlier is None:
        return None
    return latest - earlier


def _orderbook_at(history: list, target_ts: float) -> Tuple[Optional[float], Optional[float]]:
    if not history:
        return None, None
    for ts, bid, ask in reversed(history):
        if ts <= target_ts:
            return bid, ask
    _, bid, ask = history[0]
    return bid, ask


def _window_times_from_slug(slug: str) -> Tuple[Optional[int], Optional[int]]:
    match = re.search(r"-(\d{10})$", slug or "")
    if not match:
        return None, None
    start_ts = int(match.group(1))
    return start_ts, start_ts + 900


async def _orderbook_sampler(
    session: aiohttp.ClientSession,
    stop_event: asyncio.Event,
    tracked_tokens: set,
    orderbook_history: Dict[str, list],
    interval_seconds: float = 2.0,
    max_age_seconds: int = 7200,
) -> None:
    while not stop_event.is_set():
        if not tracked_tokens:
            await asyncio.sleep(interval_seconds)
            continue
        now_ts = time.time()
        token_ids = list(tracked_tokens)
        for token_id in token_ids:
            best_bid, best_ask = await fetch_order_book_top(session, token_id)
            if best_bid is None and best_ask is None:
                continue
            history = orderbook_history.setdefault(token_id, [])
            history.append((now_ts, best_bid, best_ask))
            cutoff = now_ts - max_age_seconds
            while history and history[0][0] < cutoff:
                history.pop(0)
        await asyncio.sleep(interval_seconds)


async def _poll_trades(
    session: aiohttp.ClientSession,
    user: str,
    latest_prices: Dict[str, Tuple[float, float]],
    price_history: Dict[str, list],
    orderbook_history: Dict[str, list],
    tracked_tokens: set,
    writer: csv.DictWriter,
    flush_cb,
    duration_seconds: int,
    poll_seconds: float,
    stop_event: asyncio.Event,
    include_history: bool,
    on_trade,
) -> None:
    seen = set()
    deadline = time.time() + duration_seconds
    seeded = False
    while time.time() < deadline and not stop_event.is_set():
        trades = await fetch_trades(session, user)
        if trades and not include_history and not seeded:
            seen.update(trade_key(trade) for trade in trades)
            seeded = True
            await asyncio.sleep(poll_seconds)
            continue
        for trade in reversed(trades):
            key = trade_key(trade)
            if key in seen:
                continue
            seen.add(key)
            asset = asset_from_trade(trade) or "UNKNOWN"
            token_id = str(trade.get("asset") or "")
            if token_id:
                tracked_tokens.add(token_id)
            side = (trade.get("side") or "BUY").upper()
            trade_price = float(trade.get("price") or 0)
            size = float(trade.get("size") or 0)
            observed_at = time.time()
            poly_price = await fetch_poly_price(session, token_id, side)
            best_bid, best_ask = await fetch_order_book_top(session, token_id)
            binance_price = latest_prices.get(asset, (None, None))[0]
            trade_ts = float(trade.get("timestamp") or 0)
            slug = trade.get("slug") or trade.get("eventSlug") or ""
            history = price_history.get(asset, [])
            binance_price_trade = _price_at_or_before(history, trade_ts)
            momentum_30s = _momentum_at(history, trade_ts, 30)
            momentum_60s = _momentum_at(history, trade_ts, 60)
            orderbook_hist = orderbook_history.get(token_id, [])
            best_bid_trade, best_ask_trade = _orderbook_at(orderbook_hist, trade_ts)
            window_start, window_end = _window_times_from_slug(slug)
            window_price_start = _price_at_or_before(history, window_start) if window_start else None
            window_price_end = _price_at_or_before(history, window_end) if window_end else None
            delta_window_start = None
            if binance_price_trade is not None and window_price_start is not None:
                delta_window_start = binance_price_trade - window_price_start
            record = {
                "observed_at": observed_at,
                "observed_iso": to_iso(observed_at),
                "trade_timestamp": int(trade.get("timestamp") or 0),
                "trade_iso": to_iso(trade_ts),
                "lag_seconds": observed_at - trade_ts,
                "asset": asset,
                "market_slug": slug,
                "window_start": window_start,
                "window_end": window_end,
                "seconds_into_window": trade_ts - window_start if window_start else None,
                "outcome": trade.get("outcome") or "",
                "side": side,
                "user_price": trade_price,
                "user_size": size,
                "user_amount_usdc": trade_price * size,
                "poly_price": poly_price,
                "poly_best_bid": best_bid,
                "poly_best_ask": best_ask,
                "poly_best_bid_trade": best_bid_trade,
                "poly_best_ask_trade": best_ask_trade,
                "binance_price": binance_price,
                "binance_price_trade": binance_price_trade,
                "binance_momentum_30s": momentum_30s,
                "binance_momentum_60s": momentum_60s,
                "binance_price_window_start": window_price_start,
                "binance_price_window_end": window_price_end,
                "binance_delta_window_start": delta_window_start,
                "tx_hash": trade.get("transactionHash") or key,
            }
            writer.writerow(record)
            flush_cb()
            if on_trade:
                await on_trade(record)
        await asyncio.sleep(poll_seconds)
    stop_event.set()


async def run_follow_tracker(
    profile: str,
    user: str,
    duration_seconds: int,
    poll_seconds: float,
    out_path: str,
    include_history: bool,
    ws_host: str,
    ws_port: int,
) -> int:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        resolved_user = user
        if not resolved_user and profile:
            resolved_user = await resolve_proxy_from_profile(session, profile)
        if not resolved_user:
            print("Provide --user or --profile to resolve the proxy wallet.", file=sys.stderr)
            return 1

        status = {
            "user": resolved_user,
            "profile": profile,
            "csv_path": out_path,
            "started_at": time.time(),
        }
        state = {"clients": set(), "status": status}
        stop_event = asyncio.Event()
        latest_prices: Dict[str, Tuple[float, float]] = {}
        price_history: Dict[str, list] = {}
        orderbook_history: Dict[str, list] = {}
        tracked_tokens: set = set()

        with open(out_path, "w", newline="", encoding="utf-8") as csvfile:
            writer = csv.DictWriter(
                csvfile,
                fieldnames=[
                    "observed_at",
                    "observed_iso",
                    "trade_timestamp",
                    "trade_iso",
                    "lag_seconds",
                    "asset",
                    "market_slug",
                    "window_start",
                    "window_end",
                    "seconds_into_window",
                    "outcome",
                    "side",
                    "user_price",
                    "user_size",
                    "user_amount_usdc",
                    "poly_price",
                    "poly_best_bid",
                    "poly_best_ask",
                    "poly_best_bid_trade",
                    "poly_best_ask_trade",
                    "binance_price",
                    "binance_price_trade",
                    "binance_momentum_30s",
                    "binance_momentum_60s",
                    "binance_price_window_start",
                    "binance_price_window_end",
                    "binance_delta_window_start",
                    "tx_hash",
                ],
            )
            writer.writeheader()
            csvfile.flush()

            async def on_trade(record: Dict) -> None:
                await _broadcast(state, {"type": "trade", "data": record})

            await _broadcast(state, {"type": "status", "data": status})
            ws_task = asyncio.create_task(_run_ws_server(stop_event, ws_host, ws_port, state))
            binance_task = asyncio.create_task(binance_listener(stop_event, latest_prices, price_history))
            orderbook_task = asyncio.create_task(
                _orderbook_sampler(session, stop_event, tracked_tokens, orderbook_history)
            )
            try:
                await _poll_trades(
                    session,
                    resolved_user,
                    latest_prices,
                    price_history,
                    orderbook_history,
                    tracked_tokens,
                    writer,
                    csvfile.flush,
                    duration_seconds,
                    poll_seconds,
                    stop_event,
                    include_history,
                    on_trade,
                )
            finally:
                stop_event.set()
                ws_task.cancel()
                binance_task.cancel()
                orderbook_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await ws_task
                with contextlib.suppress(asyncio.CancelledError):
                    await binance_task
                with contextlib.suppress(asyncio.CancelledError):
                    await orderbook_task
    return 0


import contextlib

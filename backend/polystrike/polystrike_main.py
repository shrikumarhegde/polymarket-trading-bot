from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
import asyncio
import logging
from typing import List

from .polystrike_bot import PolyStrikeBot
from config import Config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("PolyStrikeAPI")

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

bot = None
bot_task: asyncio.Task | None = None
connections: List[WebSocket] = []


async def broadcast_to_clients(message: dict):
    disconnected = []
    for ws in connections:
        try:
            await ws.send_json(message)
        except Exception:
            disconnected.append(ws)
    for ws in disconnected:
        connections.remove(ws)


@app.on_event("startup")
async def startup_event():
    global bot, bot_task
    logger.info("Starting PolyStrike Background Task...")
    bot = PolyStrikeBot(broadcast_func=broadcast_to_clients)
    bot_task = asyncio.create_task(bot.run())


@app.on_event("shutdown")
async def shutdown_event():
    global bot_task
    if bot_task:
        bot_task.cancel()
        try:
            await bot_task
        except asyncio.CancelledError:
            pass


@app.get("/status")
async def get_status():
    if not bot:
        return {"status": "initializing"}
    return {
        "active_contracts": len(bot.active_markets),
        "mode": "DRY RUN" if Config.DRY_RUN else "LIVE",
        "client_ready": bot.client is not None,
        "client_error": bot.client_error,
        "last_refresh": bot.last_market_refresh,
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    connections.append(websocket)
    if bot and bot.active_markets:
        try:
            await websocket.send_json({
                "type": "markets",
                "data": {
                    "entry_limit": Config.MAX_ENTRY_PRICE,
                    "min_entry": Config.MIN_ENTRY_PRICE,
                    "max_entry": Config.MAX_ENTRY_PRICE,
                    "price_buffer": Config.PRICE_BUFFER,
                    "momentum_window": Config.MOMENTUM_WINDOW_SECONDS,
                    "entry_prob_high": bot.entry_prob_high if bot else None,
                    "entry_prob_low": bot.entry_prob_low if bot else None,
                    "neutral_prob_low": bot.neutral_prob_low if bot else None,
                    "neutral_prob_high": bot.neutral_prob_high if bot else None,
                    "taker_edge": bot.taker_edge if bot else None,
                    "max_trade_usdc": bot.max_trade_usdc if bot else None,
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
                        for market in bot.active_markets
                    ],
                },
            })
        except Exception:
            pass
    try:
        while True:
            await websocket.receive_text()
    except (WebSocketDisconnect, RuntimeError):
        if websocket in connections:
            connections.remove(websocket)

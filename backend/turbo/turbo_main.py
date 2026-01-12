from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
import asyncio
import logging
from typing import List

from .turbo_bot import TurboScalpBot
from config import Config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("TurboAPI")

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

bot = None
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
    global bot
    logger.info("Starting Turbo Scalp Background Task...")
    bot = TurboScalpBot(broadcast_func=broadcast_to_clients)
    asyncio.create_task(bot.run())


@app.get("/status")
async def get_status():
    if not bot:
        return {"status": "initializing"}
    return {
        "active_contracts": len(bot.active_contracts),
        "mode": "DRY RUN" if Config.DRY_RUN else "LIVE",
        "client_ready": bot.client is not None,
        "client_error": bot.client_error,
        "last_refresh": bot.last_market_refresh,
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    connections.append(websocket)
    if bot and bot.last_markets_snapshot:
        try:
            await websocket.send_json(bot.last_markets_snapshot)
        except Exception:
            pass
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in connections:
            connections.remove(websocket)

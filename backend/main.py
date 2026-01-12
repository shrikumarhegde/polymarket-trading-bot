from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
import asyncio
import logging
from typing import List
import json

from bot import ArbSniperBot
from config import Config

# Setup Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("SniperAPI")

app = FastAPI()

# CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global State
bot = None
connections: List[WebSocket] = []

async def broadcast_to_clients(message: dict):
    """Sends JSON update to all connected UIs."""
    disconnected = []
    for ws in connections:
        try:
            await ws.send_json(message)
        except Exception:
            disconnected.append(ws)
    
    for ws in disconnected:
        connections.remove(ws)

# Bot Lifecycle
@app.on_event("startup")
async def startup_event():
    global bot
    logger.info("Starting Sniper Bot Background Task...")
    # Initialize bot with broadcast callback
    bot = ArbSniperBot(broadcast_func=broadcast_to_clients)
    
    # Run bot.run() in a separate task so it doesn't block API
    asyncio.create_task(bot.run())

# API Endpoints
@app.get("/status")
async def get_status():
    if not bot:
        return {"status": "initializing"}
    return {
        "active_contracts": len(bot.active_contracts),
        "mode": "DRY RUN" if Config.DRY_RUN else "LIVE",
        "client_ready": bot.client is not None,
        "client_error": bot.client_error,
        "last_refresh": bot.last_market_refresh
    }

@app.post("/toggle_mode")
async def toggle_mode(live: bool):
    """Switch between Test and Real Money."""
    if not bot:
        return {"error": "Bot not ready"}
    
    is_dry = bot.toggle_mode(live)
    mode_str = "DRY RUN" if is_dry else "LIVE"
    
    # Broadcast mode change
    await broadcast_to_clients({
        "type": "status",
        "data": {"mode": mode_str}
    })
    
    return {"mode": mode_str}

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
            # Keep alive
            await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in connections:
            connections.remove(websocket)

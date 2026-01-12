# Polymarket Trading Bot

Multi-strategy Polymarket trading bots plus a real-time monitoring UI. The goal is to test latency/edge-driven trading on short-duration Up/Down markets (BTC/ETH/SOL) while keeping strategies isolated and easy to run.

## Risk Warning
These bots can place real trades on Polygon. Start in dry run, use a dedicated wallet, and fund only what you can afford to lose.

## What’s Included
- **Arb Sniper** — Momentum + price-band gating. Buys Up/Down when Binance momentum crosses a buffer. Optional fast execution (market/FOK).  
  Start: `backend/start_live.sh`
- **Turbo Scalp** — 15s EMA 5/8/200 cross + slope filter.  
  Start: `backend/start_turbo.sh`
- **PolyStrike** — Probability model (spot vs strike, time left, volatility, EMA slope adjust) + edge vs best ask.  
  Start: `backend/start_polystrike.sh`
- **Follow Tracker** — Polls Polymarket activity feed for a user and streams a live feed + CSV.  
  Start: `backend/follow_user.sh`
- **Web UI** — Live prices, signals, logs, active windows, and a follow view.

## Local Setup
### 1) Backend (Python)
```bash
python -m venv backend/venv_live
source backend/venv_live/bin/activate
pip install -r requirements.txt
cp backend/.env.example backend/.env
```

### 2) Web UI (Vite)
```bash
cd web
pnpm install
pnpm dev -- --port 5174
```
Dashboard: `http://localhost:5174/`  
Follow view: `http://localhost:5174/?view=follow`

## Running a Bot (Step-by-Step)
Only **one backend** should run at a time (port 8000).

### Arb Sniper
1) Configure `backend/.env` (at minimum):
```
ARB_DRY_RUN=true
ARB_PRICE_BUFFER=50
ARB_MOMENTUM_WINDOW_SECONDS=30
ARB_MAX_ENTRY_PRICE=0.60
```
2) Run:
```bash
cd backend
./start_live.sh
```

### Turbo Scalp
1) Configure `backend/.env`:
```
SCALP_CANDLE_SECONDS=15
SCALP_SIGNAL_INTERVAL_SECONDS=20
```
2) Run:
```bash
cd backend
./start_turbo.sh
```

### PolyStrike
1) Configure `backend/.env`:
```
POLYSTRIKE_ENTRY_PROB_HIGH=0.65
POLYSTRIKE_ENTRY_PROB_LOW=0.35
POLYSTRIKE_EDGE_TAKER=0.10
```
2) Run:
```bash
cd backend
./start_polystrike.sh
```

### Follow Tracker (separate process, port 8765)
1) Configure `backend/.env`:
```
FOLLOW_PROFILE=@0x8dxd
FOLLOW_DURATION_SECONDS=3600
FOLLOW_POLL_SECONDS=5
```
2) Run:
```bash
cd backend
./follow_user.sh
```

## Strategy Details
### Arb Sniper
- Trigger: Binance momentum over a lookback window.
- Direction: momentum > buffer → Up, momentum < -buffer → Down.
- Gate: best ask must be **< 0.60** (or `ARB_MAX_ENTRY_PRICE`).
- Throttle: one trade per `ARB_TRADE_FREQUENCY_SECONDS`.
- Fast execution: `ARB_FORCE_MARKET_ORDER=true` or large momentum + `ARB_TAKER_MOMENTUM_MULTIPLIER`.

### Turbo Scalp
- 15s candles, EMA 5/8 cross with EMA 200 trend filter.
- Additional slope and gap filters to avoid chop.
- Trades only during the active 15m window.

### PolyStrike
- Computes a probability (`prob_yes`) using spot vs strike, time left, and realized volatility.
- Adjusts probability using EMA5 slope on 15s data.
- Buys only if edge vs best ask is large enough.
- Taker when edge is huge, maker when edge is moderate.

## Environment Variables (Summary)
Required for live trading:
```
POLYGON_PRIVATE_KEY=...
POLYMARKET_FUNDER=0x...
POLYMARKET_SIGNATURE_TYPE=1
```

Optional Polymarket API creds:
```
POLYMARKET_API_KEY=...
POLYMARKET_API_SECRET=...
POLYMARKET_API_PASSPHRASE=...
```

Key strategy knobs (see `backend/.env.example` for full list):
```
ARB_DRY_RUN=true
ARB_PRICE_BUFFER=50
ARB_MAX_ENTRY_PRICE=0.60
ARB_FORCE_MARKET_ORDER=false

SCALP_CANDLE_SECONDS=15
SCALP_SIGNAL_INTERVAL_SECONDS=20

POLYSTRIKE_ENTRY_PROB_HIGH=0.65
POLYSTRIKE_ENTRY_PROB_LOW=0.35
POLYSTRIKE_EDGE_TAKER=0.10
```

## Notes
- UI expects `ws://localhost:8000/ws`.
- Follow tracker uses `data-api.polymarket.com/activity` for the live feed.
- Keep your `.env` private. Only commit `.env.example`.

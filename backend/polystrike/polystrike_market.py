import json
import logging
import re
from datetime import datetime
from typing import Dict, List, Optional

import aiohttp

from config import Config

logger = logging.getLogger("PolyStrikeMarket")


class PolyStrikeMarket:
    def __init__(
        self,
        market_id: str,
        condition_id: str,
        question: str,
        description: str,
        asset_symbol: str,
        market_slug: str,
        window_start_ts: int,
        window_end_ts: int,
        token_yes: str,
        token_no: str,
        order_min_size: float,
        strike_price: Optional[float],
    ):
        self.market_id = market_id
        self.condition_id = condition_id
        self.question = question
        self.description = description
        self.asset_symbol = asset_symbol
        self.market_slug = market_slug
        self.window_start_ts = window_start_ts
        self.window_end_ts = window_end_ts
        self.token_yes = token_yes
        self.token_no = token_no
        self.order_min_size = order_min_size
        self.strike_price = strike_price
        self.last_trade_ts = 0.0

    @property
    def is_expired(self) -> bool:
        return datetime.now().timestamp() > self.window_end_ts


class PolyStrikeMarketMapper:
    def __init__(self, gamma_url: str):
        self.gamma_url = gamma_url
        self._strike_cache: Dict[str, float] = {}

    async def fetch_active_markets(self, assets: Optional[List[str]] = None) -> List[PolyStrikeMarket]:
        if assets is None:
            assets = Config.ASSET_SYMBOLS
        assets = [asset.upper() for asset in assets]

        series_slug_map = {
            "BTC": "btc-up-or-down-15m",
            "ETH": "eth-up-or-down-15m",
            "SOL": "sol-up-or-down-15m",
        }

        contracts: List[PolyStrikeMarket] = []
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for asset_symbol in assets:
                series_slug = series_slug_map.get(asset_symbol)
                if not series_slug:
                    continue
                series_url = f"{self.gamma_url}/series"
                try:
                    async with session.get(series_url, params={"slug": series_slug}) as response:
                        if response.status != 200:
                            logger.error("Failed gamma series %s: %s", series_slug, response.status)
                            continue
                        series_data = await response.json()
                except Exception as exc:
                    logger.error("Error fetching series %s: %s", series_slug, exc)
                    continue

                if not series_data:
                    continue

                events = series_data[0].get("events", [])
                now_ts = datetime.now().timestamp()
                candidates = []
                for event in events:
                    if event.get("closed"):
                        continue
                    try:
                        end_str = event.get("endDate")
                        start_str = event.get("startTime") or event.get("startDate")
                        if not end_str or not start_str:
                            continue
                        window_end_ts = datetime.fromisoformat(end_str.replace("Z", "+00:00")).timestamp()
                        window_start_ts = datetime.fromisoformat(start_str.replace("Z", "+00:00")).timestamp()
                        window_duration = window_end_ts - window_start_ts
                        if window_end_ts - now_ts > 86400:
                            continue
                        if window_end_ts < now_ts:
                            continue
                        if window_duration < 600 or window_duration > 1200:
                            continue
                        if now_ts < window_start_ts - Config.ENTRY_OPEN_LEAD_SECONDS:
                            continue
                    except Exception:
                        continue
                    candidates.append((window_start_ts, event))

                candidates.sort(key=lambda item: item[0])
                for _, event in candidates[:3]:
                    event_id = event.get("id")
                    if not event_id:
                        continue
                    event_url = f"{self.gamma_url}/events/{event_id}"
                    try:
                        async with session.get(event_url) as response:
                            if response.status != 200:
                                logger.warning("Failed to fetch event %s: %s", event_id, response.status)
                                continue
                            event_detail = await response.json()
                    except Exception as exc:
                        logger.warning("Error fetching event %s: %s", event_id, exc)
                        continue

                    for market in event_detail.get("markets", []):
                        if market.get("closed"):
                            continue
                        try:
                            end_str = market.get("endDate") or event.get("endDate")
                            start_str = market.get("eventStartTime") or event.get("startTime") or event.get("startDate")
                            if not end_str or not start_str:
                                continue
                            market_end_ts = datetime.fromisoformat(end_str.replace("Z", "+00:00")).timestamp()
                            market_start_ts = datetime.fromisoformat(start_str.replace("Z", "+00:00")).timestamp()
                            window_duration = market_end_ts - market_start_ts
                            if window_duration < 600 or window_duration > 1200:
                                continue
                        except Exception:
                            continue

                        clob_token_ids = self._parse_json_list(market.get("clobTokenIds"))
                        outcomes = self._parse_json_list(market.get("outcomes"))
                        if len(outcomes) < 2 or len(clob_token_ids) < 2:
                            continue
                        outcome_map = {
                            str(outcome).strip().lower(): token_id
                            for outcome, token_id in zip(outcomes, clob_token_ids)
                        }
                        if "up" not in outcome_map or "down" not in outcome_map:
                            continue

                        description = market.get("description") or ""
                        question = market.get("question", "")
                        strike_price = self._parse_strike(description, question)
                        if strike_price is None:
                            strike_price = await self._strike_from_binance(
                                session,
                                asset_symbol,
                                int(market_start_ts),
                            )
                        if strike_price is not None:
                            logger.info(
                                "Strike for %s %s: %.2f",
                                asset_symbol,
                                market.get("slug") or event_detail.get("slug") or "",
                                strike_price,
                            )
                        contracts.append(
                            PolyStrikeMarket(
                                market_id=market.get("id"),
                                condition_id=market.get("conditionId"),
                                question=question,
                                description=description,
                                asset_symbol=asset_symbol,
                                market_slug=market.get("slug") or event_detail.get("slug") or "",
                                window_start_ts=int(market_start_ts),
                                window_end_ts=int(market_end_ts),
                                token_yes=outcome_map["up"],
                                token_no=outcome_map["down"],
                                order_min_size=float(market.get("orderMinSize") or 0.0),
                                strike_price=strike_price,
                            )
                        )

        logger.info("Found %d active PolyStrike markets.", len(contracts))
        return contracts

    def _parse_json_list(self, value) -> List[str]:
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                if isinstance(parsed, list):
                    return parsed
            except json.JSONDecodeError:
                return []
        if isinstance(value, list):
            return value
        return []

    def _parse_strike(self, description: str, question: str) -> Optional[float]:
        for source in (description, question):
            if not source:
                continue
            match = re.search(
                r"(?:price\s*to\s*beat|strike)[:\s]*\$?([0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]+)?)",
                source,
                flags=re.IGNORECASE,
            )
            if not match:
                continue
            value = match.group(1).replace(",", "")
            try:
                strike = float(value)
            except ValueError:
                continue
            if strike > 0:
                return strike
        return None

    async def _strike_from_binance(
        self,
        session: aiohttp.ClientSession,
        asset_symbol: str,
        window_start_ts: int,
    ) -> Optional[float]:
        cache_key = f"{asset_symbol}:{window_start_ts}"
        if cache_key in self._strike_cache:
            return self._strike_cache[cache_key]
        symbol = Config.BINANCE_SYMBOLS.get(asset_symbol)
        if not symbol:
            return None
        start_ms = window_start_ts * 1000
        params = {
            "symbol": symbol.upper(),
            "interval": "1m",
            "startTime": start_ms,
            "endTime": start_ms + 60000,
            "limit": 1,
        }
        try:
            async with session.get("https://api.binance.com/api/v3/klines", params=params) as response:
                if response.status != 200:
                    return None
                data = await response.json()
        except Exception:
            return None
        if not data:
            return None
        try:
            open_price = float(data[0][1])
        except (ValueError, IndexError, TypeError):
            return None
        self._strike_cache[cache_key] = open_price
        return open_price

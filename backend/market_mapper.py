import json
import logging
import re
from datetime import datetime
from typing import List, Optional

import aiohttp

from config import Config

logger = logging.getLogger(__name__)


# @dataclass (Removed due to env conflict)
class PolymarketContract:
    def __init__(
        self,
        market_id: str,
        condition_id: str,
        question: str,
        asset_symbol: str,
        market_slug: str,
        window_start_ts: int,
        window_end_ts: int,
        outcome_token_up: str,
        outcome_token_down: str,
        order_min_size: float,
        best_ask: float = 0.0,
    ):
        self.market_id = market_id
        self.condition_id = condition_id
        self.question = question
        self.asset_symbol = asset_symbol
        self.market_slug = market_slug
        self.window_start_ts = window_start_ts
        self.window_end_ts = window_end_ts
        self.outcome_token_up = outcome_token_up
        self.outcome_token_down = outcome_token_down
        self.order_min_size = order_min_size
        self.best_ask = best_ask
        self.last_trade_ts = 0.0 # Track last trade for anti-spam

    @property
    def is_expired(self) -> bool:
        return datetime.now().timestamp() > self.window_end_ts

    def __repr__(self):
        return f"<Contract: {self.question} | {self.asset_symbol} | {self.market_slug}>"


class MarketMapper:
    """
    Finds active Polymarket contracts related to the asset (BTC/ETH/SOL)
    and extracts 15-minute Up/Down markets.
    """

    def __init__(self, gamma_url: str):
        self.gamma_url = gamma_url

    async def fetch_active_markets(self, assets: Optional[List[str]] = None) -> List[PolymarketContract]:
        """
        Fetches active markets from Gamma API and filters for 15-minute Up/Down markets.
        e.g. "Bitcoin Up or Down - January 6, 12:15PM-12:30PM ET"
        """
        if assets is None:
            assets = Config.ASSET_SYMBOLS
        assets = [asset.upper() for asset in assets]

        series_slug_map = {
            "BTC": "btc-up-or-down-15m",
            "ETH": "eth-up-or-down-15m",
            "SOL": "sol-up-or-down-15m",
        }

        contracts: List[PolymarketContract] = []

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
                            logger.error(f"Failed to fetch gamma series {series_slug}: {response.status}")
                            continue
                        series_data = await response.json()
                except Exception as e:
                    logger.error(f"Error fetching series {series_slug}: {e}")
                    continue

                if not series_data:
                    continue

                events = series_data[0].get("events", [])
                candidates = []
                now_ts = datetime.now().timestamp()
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

                        # Only interested if expires in < 24 hours (Daily/Intraday focus)
                        if window_end_ts - now_ts > 86400: # 24 hours
                            continue
                        if window_end_ts < now_ts: # Already expired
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
                                logger.warning(f"Failed to fetch event {event_id}: {response.status}")
                                continue
                            event_detail = await response.json()
                    except Exception as e:
                        logger.warning(f"Error fetching event {event_id}: {e}")
                        continue

                    for market in event_detail.get("markets", []):
                        question = market.get("question", "")

                        # Filter 1: Must be active (not resolved)
                        if market.get("closed"):
                            continue

                        # Filter 2: Must be short-term (15-min window)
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

                        try:
                            clob_token_ids_raw = market.get("clobTokenIds", [])
                            if isinstance(clob_token_ids_raw, str):
                                try:
                                    clob_token_ids = json.loads(clob_token_ids_raw)
                                except json.JSONDecodeError:
                                    clob_token_ids = []
                            else:
                                clob_token_ids = clob_token_ids_raw or []

                            outcomes_raw = market.get("outcomes", [])
                            if isinstance(outcomes_raw, str):
                                try:
                                    outcomes = json.loads(outcomes_raw)
                                except json.JSONDecodeError:
                                    outcomes = []
                            else:
                                outcomes = outcomes_raw or []

                            if len(outcomes) < 2 or len(clob_token_ids) < 2:
                                continue # Malformed

                            outcome_map = {
                                str(outcome).strip().lower(): token_id
                                for outcome, token_id in zip(outcomes, clob_token_ids)
                            }
                            if "up" not in outcome_map or "down" not in outcome_map:
                                continue

                            contract = PolymarketContract(
                                market_id=market.get("id"),
                                condition_id=market.get("conditionId"),
                                question=question,
                                asset_symbol=asset_symbol,
                                market_slug=market.get("slug") or event_detail.get("slug") or "",
                                window_start_ts=int(market_start_ts),
                                window_end_ts=int(market_end_ts),
                                outcome_token_up=outcome_map["up"],
                                outcome_token_down=outcome_map["down"],
                                order_min_size=float(market.get("orderMinSize") or 0.0),
                                best_ask=float(market.get("bestAsk", 0.0) or 0.0),
                            )
                            contracts.append(contract)

                        except Exception as e:
                            logger.warning(f"Failed to parse market {market.get('id')}: {e}")

        # [MOCK FALLBACK FOR DRY RUN]
        # If we failed to find active markets after filtering, insert a fake one to demonstrate logic.
        if len(contracts) == 0:
            if Config.FORCE_MOCK_MARKETS:
                logger.warning("[DRY RUN] No matching markets found (filtered out or empty). Injecting MOCK market to test trigger logic.")
                mock_contract = PolymarketContract(
                    market_id="mock_id_123",
                    condition_id="mock_cond",
                    question="Bitcoin Up or Down - MOCK 15M Window",
                    asset_symbol="BTC",
                    market_slug="btc-updown-15m-mock",
                    window_start_ts=int(datetime.now().timestamp() - 60),
                    window_end_ts=int(datetime.now().timestamp() + 900),
                    outcome_token_up="0xUP",
                    outcome_token_down="0xDOWN",
                    order_min_size=0.0,
                    best_ask=0.5,
                )
                contracts.append(mock_contract)
            elif Config.DRY_RUN:
                logger.warning("[DRY RUN] No matching markets found. Bot is scanning but has nothing to trade.")
            else:
                logger.warning("⚠️ [LIVE] No matching markets found! Bot is scanning but has nothing to trade.")

        logger.info(f"Found {len(contracts)} active Up/Down markets.")
        return contracts

    def _extract_strike_price(self, question: str) -> Optional[float]:
        """
        Regex to find the strike price from the question string.
        Examples:
        - "Bitcoin > $95,200 on Jan 5?"
        - "Will BTC be above 95000?"
        - "ETH above $2500.50?"
        """
        # Normalize
        q = question.lower().replace(",", "")

        # Regex for "Bitcoin > $Price" or "Above Price"
        # Look for '$' optional, then digits
        match = re.search(r"(?:bitcoin|btc).*?(?:>|above).*?\$?(\d+(?:\.\d+)?)", q)
        if match:
            try:
                price = float(match.group(1))
                # Sanity check: BTC is > $10,000 and < $500,000 (currently) to avoid weird numbers
                if 10_000 < price < 500_000:
                    return price
            except ValueError:
                pass

        return None

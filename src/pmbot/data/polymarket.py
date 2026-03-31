"""Polymarket data collector - connects to CLOB and Gamma APIs."""

import asyncio
import json
from datetime import datetime
from typing import AsyncIterator, Callable

import httpx
import structlog
import websockets
from websockets.exceptions import ConnectionClosed

from pmbot.config import settings
from pmbot.data.models import Market, MarketType, NegRiskEvent, Token

logger = structlog.get_logger()


class GammaClient:
    """Client for Polymarket Gamma API (market metadata)."""

    def __init__(self, base_url: str = settings.polymarket_gamma_url):
        self.base_url = base_url
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "GammaClient":
        self._client = httpx.AsyncClient(timeout=30.0)
        return self

    async def __aexit__(self, *args) -> None:
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Client not initialized. Use async context manager.")
        return self._client

    async def get_markets(
        self,
        limit: int = 100,
        offset: int = 0,
        active: bool = True,
        closed: bool = False,
    ) -> list[dict]:
        """Fetch markets from Gamma API."""
        params = {
            "limit": limit,
            "offset": offset,
            "active": str(active).lower(),
            "closed": str(closed).lower(),
        }

        try:
            response = await self.client.get(f"{self.base_url}/markets", params=params)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            logger.error("gamma_api_error", error=str(e), endpoint="markets")
            raise

    async def get_events(
        self,
        limit: int = 100,
        offset: int = 0,
        active: bool = True,
    ) -> list[dict]:
        """Fetch events (for NegRisk markets) from Gamma API."""
        params = {
            "limit": limit,
            "offset": offset,
            "active": str(active).lower(),
        }

        try:
            response = await self.client.get(f"{self.base_url}/events", params=params)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            logger.error("gamma_api_error", error=str(e), endpoint="events")
            raise

    async def get_all_active_markets(
        self, batch_size: int = 100, max_markets: int | None = None
    ) -> list[dict]:
        """Fetch active markets with pagination.

        Args:
            batch_size: Number of markets per request
            max_markets: Maximum markets to fetch (None for all)
        """
        all_markets = []
        offset = 0

        while True:
            markets = await self.get_markets(limit=batch_size, offset=offset, active=True)
            if not markets:
                break
            all_markets.extend(markets)
            offset += batch_size

            # Rate limiting - be nice to the API
            await asyncio.sleep(0.1)

            logger.debug("fetched_markets_batch", count=len(markets), total=len(all_markets))

            # Stop if we've reached max
            if max_markets and len(all_markets) >= max_markets:
                all_markets = all_markets[:max_markets]
                break

        return all_markets


class CLOBClient:
    """Client for Polymarket CLOB API (order book data)."""

    def __init__(self, base_url: str = settings.polymarket_clob_url):
        self.base_url = base_url
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "CLOBClient":
        self._client = httpx.AsyncClient(timeout=30.0)
        return self

    async def __aexit__(self, *args) -> None:
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Client not initialized. Use async context manager.")
        return self._client

    async def get_book(self, token_id: str) -> dict:
        """Get order book for a token."""
        try:
            response = await self.client.get(f"{self.base_url}/book", params={"token_id": token_id})
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            logger.error("clob_api_error", error=str(e), endpoint="book", token_id=token_id)
            raise

    async def get_price(self, token_id: str) -> dict:
        """Get current price for a token."""
        try:
            response = await self.client.get(f"{self.base_url}/price", params={"token_id": token_id})
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            logger.error("clob_api_error", error=str(e), endpoint="price", token_id=token_id)
            raise

    async def get_midpoint(self, token_id: str) -> dict:
        """Get midpoint price for a token."""
        try:
            response = await self.client.get(
                f"{self.base_url}/midpoint", params={"token_id": token_id}
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            logger.error("clob_api_error", error=str(e), endpoint="midpoint", token_id=token_id)
            raise

    async def get_books_for_market(self, market: dict) -> tuple[dict | None, dict | None]:
        """Get order books for both YES and NO tokens of a market."""
        tokens = market.get("tokens", [])
        yes_book = None
        no_book = None

        for token in tokens:
            token_id = token.get("token_id")
            outcome = token.get("outcome", "").upper()

            if not token_id:
                continue

            try:
                book = await self.get_book(token_id)
                if outcome == "YES":
                    yes_book = book
                elif outcome == "NO":
                    no_book = book
            except Exception as e:
                logger.warning("failed_to_get_book", token_id=token_id, error=str(e))

        return yes_book, no_book


def _calculate_depth(orders: list[list], side: str) -> float:
    """Calculate total depth from order book side."""
    total = 0.0
    for order in orders:
        if len(order) >= 2:
            price = float(order[0])
            size = float(order[1])
            total += price * size
    return total


def _get_best_price(orders: list[list], side: str) -> float | None:
    """Get best bid or ask price."""
    if not orders:
        return None
    # Orders should be sorted: bids descending, asks ascending
    return float(orders[0][0]) if orders[0] else None


def parse_market(market_data: dict, yes_book: dict | None, no_book: dict | None) -> Market:
    """Parse raw API data into Market model."""
    tokens = []

    for token_data in market_data.get("tokens", []):
        token_id = token_data.get("token_id", "")
        outcome = token_data.get("outcome", "").upper()

        # Get book data for this token
        book = yes_book if outcome == "YES" else no_book

        bids = book.get("bids", []) if book else []
        asks = book.get("asks", []) if book else []

        best_bid = _get_best_price(bids, "bid")
        best_ask = _get_best_price(asks, "ask")

        # Price is midpoint or best available
        if best_bid and best_ask:
            price = (best_bid + best_ask) / 2
        elif best_bid:
            price = best_bid
        elif best_ask:
            price = best_ask
        else:
            price = float(token_data.get("price", 0.5))

        tokens.append(
            Token(
                token_id=token_id,
                outcome=outcome,  # type: ignore
                price=price,
                best_bid=best_bid,
                best_ask=best_ask,
                bid_depth=_calculate_depth(bids, "bid"),
                ask_depth=_calculate_depth(asks, "ask"),
            )
        )

    # Determine market type
    # NegRisk markets have neg_risk=True or are part of multi-condition events
    is_negrisk = market_data.get("neg_risk", False)
    market_type = MarketType.NEGRISK if is_negrisk else MarketType.BINARY

    # Parse dates
    end_date = None
    if market_data.get("end_date_iso"):
        try:
            end_date = datetime.fromisoformat(market_data["end_date_iso"].replace("Z", "+00:00"))
        except (ValueError, TypeError):
            pass

    created_at = None
    if market_data.get("created_at"):
        try:
            created_at = datetime.fromisoformat(market_data["created_at"].replace("Z", "+00:00"))
        except (ValueError, TypeError):
            pass

    return Market(
        market_id=market_data.get("id", market_data.get("condition_id", "")),
        condition_id=market_data.get("condition_id", ""),
        question=market_data.get("question", ""),
        market_type=market_type,
        tokens=tokens,
        end_date=end_date,
        created_at=created_at,
        volume_24h=float(market_data.get("volume_24h", 0) or 0),
        liquidity=float(market_data.get("liquidity", 0) or 0),
        event_id=market_data.get("event_id"),
    )


class PolymarketCollector:
    """Main data collector combining Gamma and CLOB APIs."""

    def __init__(self):
        self.gamma = GammaClient()
        self.clob = CLOBClient()
        self._markets_cache: dict[str, dict] = {}
        self._last_refresh: datetime | None = None

    async def __aenter__(self) -> "PolymarketCollector":
        await self.gamma.__aenter__()
        await self.clob.__aenter__()
        return self

    async def __aexit__(self, *args) -> None:
        await self.gamma.__aexit__(*args)
        await self.clob.__aexit__(*args)

    async def refresh_markets(self, max_markets: int | None = None) -> int:
        """Refresh the list of active markets.

        Args:
            max_markets: Maximum markets to fetch (None for all)
        """
        markets = await self.gamma.get_all_active_markets(max_markets=max_markets)
        self._markets_cache = {m.get("condition_id", m.get("id", "")): m for m in markets}
        self._last_refresh = datetime.utcnow()
        logger.info("markets_refreshed", count=len(self._markets_cache))
        return len(self._markets_cache)

    async def get_market_with_books(self, market_id: str) -> Market | None:
        """Get a single market with full order book data."""
        market_data = self._markets_cache.get(market_id)
        if not market_data:
            return None

        yes_book, no_book = await self.clob.get_books_for_market(market_data)
        return parse_market(market_data, yes_book, no_book)

    async def scan_all_markets(self) -> AsyncIterator[Market]:
        """Scan all cached markets and yield with order book data."""
        for market_id, market_data in self._markets_cache.items():
            try:
                yes_book, no_book = await self.clob.get_books_for_market(market_data)
                yield parse_market(market_data, yes_book, no_book)

                # Rate limiting
                await asyncio.sleep(0.05)
            except Exception as e:
                logger.warning("scan_market_failed", market_id=market_id, error=str(e))
                continue

    def get_negrisk_events(self) -> dict[str, list[dict]]:
        """Group markets by event_id for NegRisk analysis."""
        events: dict[str, list[dict]] = {}
        for market in self._markets_cache.values():
            event_id = market.get("event_id")
            if event_id:
                if event_id not in events:
                    events[event_id] = []
                events[event_id].append(market)
        return events

    async def get_negrisk_event_with_books(self, event_id: str) -> NegRiskEvent | None:
        """Get a NegRisk event with all conditions and order books."""
        events = self.get_negrisk_events()
        markets_data = events.get(event_id, [])

        if not markets_data:
            return None

        markets = []
        for market_data in markets_data:
            try:
                yes_book, no_book = await self.clob.get_books_for_market(market_data)
                markets.append(parse_market(market_data, yes_book, no_book))
                await asyncio.sleep(0.05)
            except Exception as e:
                logger.warning(
                    "negrisk_market_failed",
                    market_id=market_data.get("condition_id"),
                    error=str(e),
                )

        if not markets:
            return None

        # Get event title from first market
        title = markets_data[0].get("event_title", f"Event {event_id}")

        return NegRiskEvent(
            event_id=event_id,
            title=title,
            markets=markets,
        )


class WebSocketCollector:
    """WebSocket-based real-time market data collector."""

    def __init__(
        self,
        ws_url: str = settings.polymarket_ws_url,
        on_update: Callable[[dict], None] | None = None,
    ):
        self.ws_url = ws_url
        self.on_update = on_update
        self._ws: websockets.WebSocketClientProtocol | None = None
        self._running = False
        self._subscribed_markets: set[str] = set()

    async def connect(self) -> None:
        """Establish WebSocket connection."""
        self._ws = await websockets.connect(self.ws_url)
        self._running = True
        logger.info("websocket_connected", url=self.ws_url)

    async def disconnect(self) -> None:
        """Close WebSocket connection."""
        self._running = False
        if self._ws:
            await self._ws.close()
            self._ws = None
        logger.info("websocket_disconnected")

    async def subscribe(self, asset_ids: list[str]) -> None:
        """Subscribe to market updates."""
        if not self._ws:
            raise RuntimeError("WebSocket not connected")

        for asset_id in asset_ids:
            subscribe_msg = {
                "type": "subscribe",
                "channel": "market",
                "assets_ids": [asset_id],
            }
            await self._ws.send(json.dumps(subscribe_msg))
            self._subscribed_markets.add(asset_id)

        logger.info("subscribed_to_markets", count=len(asset_ids))

    async def listen(self) -> AsyncIterator[dict]:
        """Listen for market updates."""
        if not self._ws:
            raise RuntimeError("WebSocket not connected")

        while self._running:
            try:
                message = await self._ws.recv()
                data = json.loads(message)

                if self.on_update:
                    self.on_update(data)

                yield data

            except ConnectionClosed:
                logger.warning("websocket_connection_closed")
                break
            except Exception as e:
                logger.error("websocket_error", error=str(e))
                await asyncio.sleep(1)

    async def run_forever(self) -> None:
        """Run the WebSocket listener indefinitely with reconnection."""
        while self._running:
            try:
                await self.connect()
                # Re-subscribe to markets after reconnect
                if self._subscribed_markets:
                    await self.subscribe(list(self._subscribed_markets))

                async for data in self.listen():
                    pass  # Processing happens in on_update callback

            except Exception as e:
                logger.error("websocket_run_error", error=str(e))
                await asyncio.sleep(5)  # Wait before reconnect

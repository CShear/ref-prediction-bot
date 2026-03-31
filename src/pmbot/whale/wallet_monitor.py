"""Monitor individual whale wallets for new trades."""

from datetime import datetime, timezone

import httpx
from asyncio_throttle import Throttler
import structlog

from pmbot.config import settings
from pmbot.data import database as db

logger = structlog.get_logger()


class WalletMonitor:
    """Polls the Polymarket Data API for trades by tracked wallets."""

    def __init__(self):
        self._base_url = settings.polymarket_data_api_url
        # 90 req/min to stay safely under ~100 limit
        self._throttler = Throttler(rate_limit=90, period=60)
        # Track the latest trade timestamp per wallet to avoid re-processing
        self._last_seen: dict[str, str] = {}

    async def poll_all_wallets(self) -> int:
        """Poll every tracked wallet for new trades.

        Returns total new trades found.
        """
        wallets = await db.get_all_watched_wallets()
        new_count = 0

        async with httpx.AsyncClient(timeout=30.0) as client:
            for wallet in wallets:
                try:
                    new_count += await self._poll_wallet(client, wallet)
                except Exception as e:
                    logger.warning(
                        "wallet_poll_failed",
                        wallet=wallet[:10],
                        error=str(e),
                    )

        if new_count:
            logger.info("wallet_poll_complete", new_trades=new_count, wallets_polled=len(wallets))
        return new_count

    async def _poll_wallet(self, client: httpx.AsyncClient, wallet: str) -> int:
        """Poll a single wallet for new trades via the activity endpoint.

        Uses /activity?type=TRADE instead of /trades because the trades
        endpoint returns 0 for some wallets while activity works reliably.
        """
        async with self._throttler:
            params: dict = {
                "user": wallet,
                "type": "TRADE",
                "limit": 50,
            }
            response = await client.get(
                f"{self._base_url}/activity", params=params
            )
            response.raise_for_status()
            activities = response.json()

        if not isinstance(activities, list):
            return 0

        new_count = 0
        for activity in activities:
            # Activity records use transactionHash as unique identifier
            tx_hash = activity.get("transactionHash", "")
            if not tx_hash:
                continue

            # Build unique trade_id from wallet prefix + tx hash
            trade_id = f"{wallet[:10]}_{tx_hash}"

            # Parse side: activity has "side" (BUY/SELL) and "outcome" (Yes/No)
            side = activity.get("side", "BUY")
            outcome = activity.get("outcome", "Yes")

            # Parse size from USDC amount (activity uses "usdcSize")
            size = float(activity.get("usdcSize", 0) or activity.get("size", 0) or 0)
            price = float(activity.get("price", 0) or 0)

            # Convert Unix timestamp to ISO format for SQLite datetime queries
            raw_ts = activity.get("timestamp", "")
            if isinstance(raw_ts, (int, float)):
                ts_iso = datetime.fromtimestamp(raw_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
            elif isinstance(raw_ts, str) and raw_ts.isdigit():
                ts_iso = datetime.fromtimestamp(int(raw_ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
            else:
                ts_iso = raw_ts or datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

            inserted = await db.insert_whale_trade(
                trade_id=trade_id,
                wallet_address=wallet,
                market_id=activity.get("conditionId", activity.get("market", "")),
                market_question=activity.get("title", activity.get("question", "")),
                market_slug=activity.get("slug", activity.get("eventSlug", "")),
                token_id=str(activity.get("asset", "")),
                side=side,
                outcome=outcome,
                size=size,
                price=price,
                timestamp=ts_iso,
            )
            if inserted:
                new_count += 1

        return new_count

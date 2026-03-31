"""Poll the Polymarket leaderboard for top trader wallets."""

from datetime import datetime

import httpx
import structlog

from pmbot.config import settings
from pmbot.data import database as db

logger = structlog.get_logger()

CATEGORIES = ["OVERALL", "POLITICS", "SPORTS", "CRYPTO"]
TIME_PERIODS = ["WEEK", "MONTH"]


class LeaderboardPoller:
    """Polls Polymarket Data API leaderboard and maintains whale watchlist."""

    def __init__(self):
        self._base_url = settings.polymarket_data_api_url

    async def refresh_watchlist(self) -> int:
        """Fetch leaderboard across categories and update watchlist.

        Returns total unique wallets tracked.
        """
        seen: set[str] = set()
        total_upserted = 0

        async with httpx.AsyncClient(timeout=30.0) as client:
            for category in CATEGORIES:
                for period in TIME_PERIODS:
                    try:
                        entries = await self._fetch_leaderboard(
                            client, category, period
                        )
                        for entry in entries:
                            wallet = entry.get("proxyWallet", "")
                            if not wallet:
                                continue
                            # Skip low-volume accounts — likely lucky small bettors
                            volume = float(entry.get("vol", 0))
                            if volume < settings.whale_min_volume:
                                continue
                            seen.add(wallet)
                            await db.upsert_whale_wallet(
                                wallet_address=wallet,
                                username=entry.get("userName"),
                                rank=int(entry.get("rank", 0)),
                                category=category,
                                time_period=period,
                                total_pnl=float(entry.get("pnl", 0)),
                                volume=float(entry.get("vol", 0)),
                                last_updated=datetime.utcnow().isoformat(),
                            )
                            total_upserted += 1
                    except Exception as e:
                        logger.warning(
                            "leaderboard_fetch_failed",
                            category=category,
                            period=period,
                            error=str(e),
                        )

        logger.info(
            "watchlist_refreshed",
            unique_wallets=len(seen),
            total_entries=total_upserted,
        )
        return len(seen)

    async def _fetch_leaderboard(
        self,
        client: httpx.AsyncClient,
        category: str,
        time_period: str,
    ) -> list[dict]:
        """Fetch one page of the leaderboard."""
        params = {
            "category": category,
            "timePeriod": time_period,
            "orderBy": "PNL",
            "limit": settings.whale_watchlist_size,
            "offset": 0,
        }
        response = await client.get(
            f"{self._base_url}/v1/leaderboard", params=params
        )
        response.raise_for_status()
        data = response.json()
        # API returns a list directly
        return data if isinstance(data, list) else []

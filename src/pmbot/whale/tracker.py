"""Whale tracker — orchestrates leaderboard polling, wallet monitoring, and consensus detection."""

import structlog

from pmbot.data.models import ConsensusSignal
from pmbot.whale.leaderboard import LeaderboardPoller
from pmbot.whale.wallet_monitor import WalletMonitor
from pmbot.whale.consensus import ConsensusDetector

logger = structlog.get_logger()


class WhaleTracker:
    """Top-level orchestrator for whale tracking."""

    def __init__(self):
        self.leaderboard = LeaderboardPoller()
        self.wallet_monitor = WalletMonitor()
        self.consensus = ConsensusDetector()

    async def refresh_leaderboard(self) -> int:
        """Refresh whale watchlist from leaderboard. Returns unique wallet count."""
        return await self.leaderboard.refresh_watchlist()

    async def poll_wallets(self) -> int:
        """Poll all tracked wallets for new trades. Returns new trade count."""
        return await self.wallet_monitor.poll_all_wallets()

    async def get_consensus_signals(self) -> list[ConsensusSignal]:
        """Get all current consensus signals across markets."""
        return await self.consensus.detect_all_consensus()

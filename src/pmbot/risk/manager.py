"""Risk manager — enforce position limits and track exposure."""

import structlog

from pmbot.config import settings
from pmbot.data import database as db

logger = structlog.get_logger()


class RiskManager:
    """Enforces position limits and tracks portfolio risk."""

    async def check_limits(self, proposed_size: float) -> tuple[bool, str]:
        """Check if a proposed trade is within risk limits.

        Returns (allowed, reason).
        """
        bankroll = settings.initial_bankroll  # TODO: track actual bankroll from positions
        max_position = bankroll * settings.max_position_pct

        # Check single position size
        if proposed_size > max_position:
            return False, (
                f"Position ${proposed_size:.0f} exceeds max "
                f"${max_position:.0f} ({settings.max_position_pct:.0%} of bankroll)"
            )

        # Check total exposure (only count trades matching current mode)
        paper = settings.enable_paper_trading
        trades = await db.get_open_trades(paper=paper)
        current_exposure = sum(t.get("size", 0) for t in trades)
        max_exposure = bankroll * settings.max_exposure_pct

        if current_exposure + proposed_size > max_exposure:
            return False, (
                f"Total exposure ${current_exposure + proposed_size:.0f} would exceed "
                f"max ${max_exposure:.0f} ({settings.max_exposure_pct:.0%})"
            )

        return True, "OK"

    async def get_exposure(self) -> float:
        """Get current total exposure in USD."""
        trades = await db.get_open_trades(paper=settings.enable_paper_trading)
        return sum(t.get("size", 0) for t in trades)

    async def get_open_position_count(self) -> int:
        """Get count of open positions."""
        trades = await db.get_open_trades(paper=settings.enable_paper_trading)
        return len(trades)

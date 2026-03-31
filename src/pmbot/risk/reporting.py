"""Performance reporting — daily P&L and Brier score tracking."""

from datetime import datetime

import structlog

from pmbot.config import settings
from pmbot.data import database as db

logger = structlog.get_logger()


class PerformanceReporter:
    """Generates daily performance reports."""

    async def generate_daily_stats(self) -> dict:
        """Generate comprehensive stats dict for the daily report."""
        paper = settings.enable_paper_trading
        stats = await db.get_full_stats(paper=paper)

        today = datetime.utcnow().strftime("%Y-%m-%d")
        mode = "paper" if paper else "live"

        total_pnl = stats.get("total_pnl", 0) or 0
        bankroll = settings.initial_bankroll + total_pnl

        result = {
            "date": today,
            "mode": mode,
            "initial_bankroll": settings.initial_bankroll,
            "bankroll": bankroll,
            **stats,
        }

        # Generate insights
        insights = []
        resolved = stats.get("resolved_trades", 0) or 0
        wins = stats.get("wins", 0) or 0
        total = stats.get("total_trades", 0) or 0

        if resolved >= 5:
            wr = wins / resolved
            if wr >= 0.6:
                insights.append(f"Win rate {wr:.0%} is above breakeven")
            elif wr <= 0.4:
                insights.append(f"Win rate {wr:.0%} is below breakeven — review signal quality")

        if total_pnl > 0:
            roi = total_pnl / settings.initial_bankroll * 100
            insights.append(f"ROI: {roi:+.1f}% on ${settings.initial_bankroll:.0f} bankroll")
        elif total_pnl < 0:
            drawdown = abs(total_pnl) / settings.initial_bankroll * 100
            insights.append(f"Drawdown: {drawdown:.1f}% of bankroll")

        open_positions = stats.get("open_positions", 0) or 0
        if open_positions > 10:
            insights.append(f"{open_positions} open positions — consider if too diversified")

        if not mode == "paper" and total == 0:
            insights.append("No live trades yet — check if signals are generating")

        result["insights"] = insights

        logger.info(
            "daily_report",
            date=today,
            mode=mode,
            trades=total,
            resolved=resolved,
            pnl=f"${total_pnl:+.2f}",
        )
        return result

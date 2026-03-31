"""Main application runner — wires all modules together and runs the scheduler."""

import asyncio

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
import structlog

from pmbot.config import settings
from pmbot.data import database as db
from pmbot.whale.tracker import WhaleTracker
from pmbot.ai.engine import AIEngine
from pmbot.signals.combiner import SignalCombiner
from pmbot.telegram.bot import TelegramAlertBot
from pmbot.execution.executor import TradeExecutor
from pmbot.execution.resolver import TradeResolver
from pmbot.risk.manager import RiskManager
from pmbot.risk.reporting import PerformanceReporter
from pmbot.telegram.formatters import (
    format_trade_resolution,
    format_resolution_summary,
    format_daily_insights,
    format_whale_entries,
)

logger = structlog.get_logger()


class AppRunner:
    """Wires all modules together and runs the main event loop."""

    def __init__(self):
        self.whale_tracker = WhaleTracker()
        self.ai_engine: AIEngine | None = None
        self.combiner: SignalCombiner | None = None
        self.telegram: TelegramAlertBot | None = None
        self.executor = TradeExecutor()
        self.resolver = TradeResolver()
        self.risk = RiskManager()
        self.reporter = PerformanceReporter()
        self.scheduler = AsyncIOScheduler(timezone=settings.scheduler_timezone)
        self._running = False

    async def start(self) -> None:
        """Initialize all modules and start the scheduler."""
        # Init database
        await db.init_database()

        # Init AI engine (requires Claude API key)
        if settings.claude_api_key:
            self.ai_engine = AIEngine()
            self.combiner = SignalCombiner(self.whale_tracker, self.ai_engine)
        else:
            logger.warning("claude_api_key_not_set", msg="AI engine disabled")

        # Init Telegram bot
        if settings.telegram_bot_token and settings.telegram_chat_id:
            self.telegram = TelegramAlertBot(
                on_approve=self._on_trade_approve,
                on_half=self._on_trade_half,
                on_skip=self._on_trade_skip,
            )
            await self.telegram.start()
        else:
            logger.warning("telegram_not_configured", msg="Telegram alerts disabled")

        # Run leaderboard refresh immediately at startup (before scheduler)
        await self._job_refresh_leaderboard()

        # Schedule jobs
        self._schedule_jobs()
        self.scheduler.start()

        self._running = True
        mode = "PAPER" if settings.enable_paper_trading else "LIVE"
        logger.info("app_started", mode=mode, bankroll=settings.initial_bankroll)

        # Telegram signal alerts suppressed during paper testing phase.
        # Daily report + /status /positions commands still active.

    async def stop(self) -> None:
        """Gracefully shut down."""
        self._running = False
        self.scheduler.shutdown(wait=False)
        if self.telegram:
            await self.telegram.stop()
        logger.info("app_stopped")

    def _schedule_jobs(self) -> None:
        """Set up all periodic jobs."""
        # Refresh leaderboard every 15 min (initial run handled in start())
        self.scheduler.add_job(
            self._job_refresh_leaderboard,
            IntervalTrigger(minutes=settings.leaderboard_refresh_interval_min),
            id="refresh_leaderboard",
        )

        # Poll whale wallets every 30 sec
        self.scheduler.add_job(
            self._job_poll_wallets,
            IntervalTrigger(seconds=settings.whale_poll_interval_sec),
            id="poll_wallets",
        )

        # Check for signals every 2 min
        if self.combiner:
            self.scheduler.add_job(
                self._job_check_signals,
                IntervalTrigger(minutes=2),
                id="check_signals",
            )

        # Check for resolved trades daily at 11:50 PM (before daily report)
        self.scheduler.add_job(
            self._job_check_resolutions,
            CronTrigger(hour=23, minute=50),
            id="check_resolutions",
        )

        # Daily report at 11:59 PM
        self.scheduler.add_job(
            self._job_daily_report,
            CronTrigger(hour=23, minute=59),
            id="daily_report",
        )

    # --- Scheduled jobs ---

    async def _job_refresh_leaderboard(self) -> None:
        try:
            count = await self.whale_tracker.refresh_leaderboard()
            logger.info("leaderboard_refreshed", wallets=count)
        except Exception as e:
            logger.error("leaderboard_job_failed", error=str(e))

    async def _job_poll_wallets(self) -> None:
        try:
            new = await self.whale_tracker.poll_wallets()
            if new:
                logger.debug("new_whale_trades", count=new)
        except Exception as e:
            logger.error("wallet_poll_job_failed", error=str(e))

    async def _job_check_signals(self) -> None:
        try:
            if not self.combiner:
                return
            await self.combiner.generate_signals(on_signal=self._handle_signal)
        except Exception as e:
            logger.error("signal_check_job_failed", error=str(e))

    async def _handle_signal(self, signal) -> None:
        """Handle a newly generated signal — alert + trade immediately."""
        # Auto-execute: paper mode always, live mode when auto_execute is True
        if settings.enable_paper_trading or settings.auto_execute:
            await self._auto_execute(signal)
        else:
            # Live mode with manual Telegram approval
            if self.telegram and signal.expires_at:
                self.scheduler.add_job(
                    self.telegram.expire_signal,
                    "date",
                    run_date=signal.expires_at,
                    args=[signal.signal_id],
                    id=f"expire_{signal.signal_id}",
                )

    async def _auto_execute(self, signal) -> None:
        """Auto-execute a trade (paper or live) for data collection."""
        allowed, reason = await self.risk.check_limits(signal.suggested_position_size)
        if not allowed:
            logger.info(
                "risk_limit_denied",
                signal_id=signal.signal_id,
                size=f"${signal.suggested_position_size:.0f}",
                reason=reason,
            )
            return

        mode = "paper" if settings.enable_paper_trading else "live"
        try:
            trade = await self.executor.execute(
                signal.signal_id, signal.suggested_position_size
            )
            logger.info(
                f"auto_{mode}_trade",
                signal_id=signal.signal_id,
                side=signal.recommended_side,
                size=f"${signal.suggested_position_size:.0f}",
            )
            # Send Telegram notification for live trades
            if not settings.enable_paper_trading and self.telegram:
                await self.telegram.send_execution_confirmation(trade)
                # Include whale entry context
                try:
                    entries = await db.get_whale_entry_summary(signal.market_id)
                    whale_msg = format_whale_entries(
                        entries, signal.recommended_side,
                        trade.executed_price or trade.limit_price,
                    )
                    if whale_msg:
                        await self.telegram.send_message(whale_msg)
                except Exception as e:
                    logger.warning("whale_entries_msg_failed", error=str(e))
        except Exception as e:
            logger.error(
                f"auto_{mode}_trade_failed",
                signal_id=signal.signal_id,
                error=str(e),
            )
            if not settings.enable_paper_trading and self.telegram:
                await self.telegram.send_message(
                    f"Trade failed: {e}"
                )

    async def _job_check_resolutions(self) -> None:
        try:
            resolved = await self.resolver.check_resolutions()
            if resolved and self.telegram:
                # Send individual notifications for live trades
                for trade in resolved:
                    if not trade.get("paper_trade"):
                        await self.telegram.send_message(
                            format_trade_resolution(trade)
                        )
                # Send batch summary if multiple resolved
                if len(resolved) > 1:
                    await self.telegram.send_message(
                        format_resolution_summary(resolved)
                    )
                elif len(resolved) == 1 and resolved[0].get("paper_trade"):
                    # Single paper trade — still send a brief note
                    t = resolved[0]
                    await self.telegram.send_message(
                        format_trade_resolution(t)
                    )
        except Exception as e:
            logger.error("resolution_check_job_failed", error=str(e))

        try:
            pred_count = await self.resolver.resolve_predictions()
            if pred_count:
                logger.info("predictions_resolved", count=pred_count)
        except Exception as e:
            logger.error("prediction_resolution_job_failed", error=str(e))

    async def _job_daily_report(self) -> None:
        try:
            stats = await self.reporter.generate_daily_stats()
            if self.telegram:
                await self.telegram.send_message(format_daily_insights(stats))
        except Exception as e:
            logger.error("daily_report_job_failed", error=str(e))

    # --- Trade callbacks ---

    async def _on_trade_approve(self, signal_id: str, size: float) -> None:
        """Called when user approves a trade via Telegram."""
        allowed, reason = await self.risk.check_limits(size)
        if not allowed:
            if self.telegram:
                await self.telegram.send_message(f"Trade blocked: {reason}")
            return

        try:
            trade = await self.executor.execute(signal_id, size)
            if self.telegram:
                await self.telegram.send_execution_confirmation(trade)
        except Exception as e:
            logger.error("trade_execution_failed", signal_id=signal_id, error=str(e))
            if self.telegram:
                await self.telegram.send_message(f"Trade failed: {e}")

    async def _on_trade_half(self, signal_id: str, size: float) -> None:
        """Called when user approves at half size."""
        await self._on_trade_approve(signal_id, size)

    async def _on_trade_skip(self, signal_id: str) -> None:
        """Called when user skips a signal."""
        logger.info("signal_skipped", signal_id=signal_id)

    async def run_forever(self) -> None:
        """Block until stopped."""
        try:
            while self._running:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            pass

"""Telegram alert bot — handles alerts, commands, and trade approval callbacks."""

import asyncio

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)
import structlog

from pmbot.config import settings
from pmbot.data import database as db
from pmbot.data.models import TradingSignal, ExecutedTrade
from pmbot.telegram.formatters import (
    format_trading_alert,
    format_execution_confirmation,
    format_status,
)

logger = structlog.get_logger()


class TelegramAlertBot:
    """Telegram bot for sending alerts and handling trade approvals."""

    def __init__(self, on_approve=None, on_half=None, on_skip=None):
        """Initialize bot.

        Args:
            on_approve: async callback(signal_id, full_size) called when user approves.
            on_half: async callback(signal_id, half_size) called when user picks half size.
            on_skip: async callback(signal_id) called when user skips.
        """
        if not settings.telegram_bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN must be set")
        if not settings.telegram_chat_id:
            raise ValueError("TELEGRAM_CHAT_ID must be set")

        self._token = settings.telegram_bot_token
        self._chat_id = settings.telegram_chat_id
        self._on_approve = on_approve
        self._on_half = on_half
        self._on_skip = on_skip
        self._app: Application | None = None
        # Cache signals for callback lookups
        self._pending_signals: dict[str, TradingSignal] = {}

    async def start(self) -> None:
        """Build and start the Telegram bot (non-blocking)."""
        self._app = (
            Application.builder()
            .token(self._token)
            .build()
        )

        self._app.add_handler(CommandHandler("start", self._cmd_start))
        self._app.add_handler(CommandHandler("status", self._cmd_status))
        self._app.add_handler(CommandHandler("positions", self._cmd_positions))
        self._app.add_handler(CallbackQueryHandler(self._handle_callback))

        await self._app.initialize()
        await self._app.start()
        await self._app.updater.start_polling(drop_pending_updates=True)
        logger.info("telegram_bot_started")

    async def stop(self) -> None:
        """Stop the Telegram bot."""
        if self._app:
            await self._app.updater.stop()
            await self._app.stop()
            await self._app.shutdown()
            logger.info("telegram_bot_stopped")

    async def send_alert(self, signal: TradingSignal) -> None:
        """Send a trading alert with approval buttons."""
        self._pending_signals[signal.signal_id] = signal

        text = format_trading_alert(signal)
        keyboard = [
            [
                InlineKeyboardButton(
                    "APPROVE",
                    callback_data=f"approve:{signal.signal_id}",
                ),
                InlineKeyboardButton(
                    "HALF SIZE",
                    callback_data=f"half:{signal.signal_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    "SKIP",
                    callback_data=f"skip:{signal.signal_id}",
                ),
            ],
        ]

        if self._app:
            await self._app.bot.send_message(
                chat_id=self._chat_id,
                text=text,
                reply_markup=InlineKeyboardMarkup(keyboard),
            )

    async def send_message(self, text: str) -> None:
        """Send a plain text message."""
        if self._app:
            await self._app.bot.send_message(chat_id=self._chat_id, text=text)

    async def send_execution_confirmation(self, trade: ExecutedTrade) -> None:
        """Send trade execution confirmation."""
        await self.send_message(format_execution_confirmation(trade))

    # --- Command handlers ---

    async def _cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.message:
            await update.message.reply_text(
                "Polymarket Hybrid Trading Bot active.\n"
                "Commands: /status /positions"
            )

    async def _cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.message:
            # Simple status for now
            trades = await db.get_open_trades()
            exposure = sum(t.get("size", 0) for t in trades)
            text = format_status(
                bankroll=settings.initial_bankroll,
                exposure=exposure,
                open_count=len(trades),
            )
            await update.message.reply_text(text)

    async def _cmd_positions(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.message:
            trades = await db.get_open_trades()
            if not trades:
                await update.message.reply_text("No open positions.")
                return
            lines = ["--- OPEN POSITIONS ---\n"]
            for t in trades[:10]:
                lines.append(
                    f"  {t.get('side', '?')} {t.get('market_question', '?')[:40]}... "
                    f"${t.get('size', 0):.0f}"
                )
            await update.message.reply_text("\n".join(lines))

    # --- Callback handler ---

    async def _handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not query or not query.data:
            return
        await query.answer()

        parts = query.data.split(":", 1)
        if len(parts) != 2:
            return
        action, signal_id = parts

        signal = self._pending_signals.get(signal_id)
        if not signal:
            await query.edit_message_text("Signal expired or not found.")
            return

        # Remove from pending
        self._pending_signals.pop(signal_id, None)

        if action == "approve" and self._on_approve:
            await db.update_signal_status(signal_id, "approved")
            await self._on_approve(signal_id, signal.suggested_position_size)
            await query.edit_message_text(
                format_trading_alert(signal) + "\n\n>> APPROVED"
            )
        elif action == "half" and self._on_half:
            await db.update_signal_status(signal_id, "approved")
            await self._on_half(signal_id, signal.suggested_position_size / 2)
            await query.edit_message_text(
                format_trading_alert(signal) + "\n\n>> APPROVED (half size)"
            )
        elif action == "skip":
            await db.update_signal_status(signal_id, "skipped")
            if self._on_skip:
                await self._on_skip(signal_id)
            await query.edit_message_text(
                format_trading_alert(signal) + "\n\n>> SKIPPED"
            )

    async def expire_signal(self, signal_id: str) -> None:
        """Mark a signal as expired (called by scheduler after timeout)."""
        if signal_id in self._pending_signals:
            self._pending_signals.pop(signal_id, None)
            await db.update_signal_status(signal_id, "expired")
            logger.info("signal_expired", signal_id=signal_id)

"""Trade resolver — checks if paper trades' markets have resolved and calculates P&L."""

import asyncio
import json
from datetime import datetime

import httpx
import structlog

from pmbot.config import settings
from pmbot.data import database as db

logger = structlog.get_logger()


class TradeResolver:
    """Periodically checks open paper trades and resolves them when markets settle."""

    async def check_resolutions(self) -> list[dict]:
        """Check all unresolved trades. Returns list of newly resolved trade dicts."""
        unresolved = await self._get_unresolved_trades()
        if not unresolved:
            return []

        resolved = []
        async with httpx.AsyncClient(timeout=15.0) as client:
            for trade in unresolved:
                try:
                    result = await self._check_trade(client, trade)
                    if result:
                        resolved.append(result)
                except Exception as e:
                    logger.warning(
                        "resolution_check_failed",
                        trade_id=trade["trade_id"],
                        error=str(e),
                    )
                # Rate-limit Gamma API calls to avoid 429s
                await asyncio.sleep(0.3)

        if resolved:
            logger.info("trades_resolved", count=len(resolved))
        return resolved

    async def resolve_predictions(self) -> int:
        """Resolve AI predictions whose markets have settled. Returns count of resolved markets."""
        unresolved = await db.get_unresolved_prediction_markets()
        if not unresolved:
            return 0

        resolved_count = 0
        async with httpx.AsyncClient(timeout=15.0) as client:
            for entry in unresolved:
                try:
                    outcome = await self._check_market_outcome(
                        client, entry["market_id"], entry.get("market_slug") or ""
                    )
                    if outcome is not None:
                        updated = await db.resolve_prediction_outcomes(
                            entry["market_id"], outcome
                        )
                        resolved_count += 1
                        logger.debug(
                            "predictions_resolved",
                            market_id=entry["market_id"][:12],
                            outcome_price=outcome,
                            rows=updated,
                        )
                except Exception as e:
                    logger.warning(
                        "prediction_resolution_failed",
                        market_id=entry["market_id"][:12],
                        error=str(e),
                    )
                await asyncio.sleep(0.3)

        if resolved_count:
            logger.info("prediction_markets_resolved", count=resolved_count)
        return resolved_count

    async def _check_market_outcome(
        self, client: httpx.AsyncClient, market_id: str, market_slug: str
    ) -> float | None:
        """Check if a market has resolved. Returns YES outcome price (1.0 or 0.0) or None."""
        market_data = None

        if market_slug:
            resp = await client.get(
                f"{settings.polymarket_gamma_url}/markets",
                params={"slug": market_slug, "limit": 1},
            )
            resp.raise_for_status()
            markets = resp.json()
            if markets and isinstance(markets[0], dict):
                market_data = markets[0]

        if not market_data:
            resp = await client.get(
                f"{settings.polymarket_gamma_url}/markets",
                params={"condition_id": market_id, "limit": 1},
            )
            resp.raise_for_status()
            markets = resp.json()
            if markets and isinstance(markets[0], dict):
                market_data = markets[0]

        if not market_data:
            return None

        outcome_prices_raw = market_data.get("outcomePrices")
        if not outcome_prices_raw:
            return None

        try:
            if isinstance(outcome_prices_raw, str):
                outcome_prices = json.loads(outcome_prices_raw)
            else:
                outcome_prices = outcome_prices_raw
            prices = [float(p) for p in outcome_prices]
        except (ValueError, TypeError, json.JSONDecodeError):
            return None

        if not any(p >= 0.95 for p in prices):
            return None

        # Round to binary outcome: prices[0] is YES outcome price
        # Gamma returns values like 0.9995 or 0.0005 instead of exact 1.0/0.0
        yes_price = prices[0]
        return 1.0 if yes_price >= 0.5 else 0.0

    async def _get_unresolved_trades(self) -> list[dict]:
        """Get all paper trades that haven't been resolved yet."""
        import aiosqlite
        async with aiosqlite.connect(settings.database_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute(
                """SELECT t.trade_id, t.signal_id, t.market_id, t.market_question,
                          t.side, t.size, t.executed_price, t.paper_trade,
                          s.market_slug, s.current_price, s.expected_edge,
                          s.ai_probability, s.whale_consensus_pct, s.whale_count,
                          s.confidence_score
                   FROM executed_trades t
                   LEFT JOIN trading_signals s ON t.signal_id = s.signal_id
                   WHERE t.outcome IS NULL OR t.outcome = 'open'
                """
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def _check_trade(
        self, client: httpx.AsyncClient, trade: dict
    ) -> dict | None:
        """Check if a single trade's market has resolved. Returns resolved trade dict or None."""
        market_slug = trade.get("market_slug") or ""
        market_id = trade["market_id"]

        # Try slug lookup first, then condition_id
        market_data = None
        if market_slug:
            resp = await client.get(
                f"{settings.polymarket_gamma_url}/markets",
                params={"slug": market_slug, "limit": 1},
            )
            resp.raise_for_status()
            markets = resp.json()
            if markets and isinstance(markets[0], dict):
                market_data = markets[0]

        if not market_data:
            resp = await client.get(
                f"{settings.polymarket_gamma_url}/markets",
                params={"condition_id": market_id, "limit": 1},
            )
            resp.raise_for_status()
            markets = resp.json()
            if markets and isinstance(markets[0], dict):
                market_data = markets[0]

        if not market_data:
            return None

        # Check if resolved via outcomePrices
        outcome_prices_raw = market_data.get("outcomePrices")
        if not outcome_prices_raw:
            return None

        # outcomePrices comes as a JSON string like '["1", "0"]' from Gamma API
        try:
            if isinstance(outcome_prices_raw, str):
                outcome_prices = json.loads(outcome_prices_raw)
            else:
                outcome_prices = outcome_prices_raw
            prices = [float(p) for p in outcome_prices]
        except (ValueError, TypeError, json.JSONDecodeError):
            return False

        # Not resolved if no price is at 1.0 (or very close)
        if not any(p >= 0.95 for p in prices):
            return None

        # Determine winning outcome
        # outcomePrices[0] = YES/first outcome, outcomePrices[1] = NO/second outcome
        outcomes_raw = market_data.get("outcomes", '["YES", "NO"]')
        if isinstance(outcomes_raw, str):
            try:
                outcomes = json.loads(outcomes_raw)
            except (json.JSONDecodeError, ValueError):
                outcomes = ["YES", "NO"]
        else:
            outcomes = outcomes_raw
        winning_index = prices.index(max(prices))
        winning_outcome = outcomes[winning_index] if winning_index < len(outcomes) else "YES"

        # Did our trade win?
        trade_side = trade["side"].upper()
        entry_price = trade.get("executed_price") or trade.get("current_price") or 0.5
        size = trade["size"]

        # For binary: BUY YES wins if YES resolves to 1, BUY NO wins if NO resolves to 1
        # For multi-outcome: BUY <outcome> wins if that outcome resolves to 1
        if trade_side == "YES":
            won = winning_outcome.upper() in ("YES", outcomes[0].upper()) if outcomes else prices[0] >= 0.95
        elif trade_side == "NO":
            won = winning_outcome.upper() in ("NO", outcomes[1].upper()) if len(outcomes) > 1 else prices[1] >= 0.95
        else:
            # Multi-outcome: check if our side matches the winner
            won = trade_side.upper() == winning_outcome.upper()

        # Calculate P&L
        # If won: profit = size * (1 - entry_price) / entry_price
        #   (bought at entry_price, resolves to 1.0)
        # If lost: loss = -size
        #   (bought at entry_price, resolves to 0.0)
        if won:
            pnl = size * (1.0 - entry_price) / entry_price if entry_price > 0 else 0
            outcome_str = "won"
        else:
            pnl = -size
            outcome_str = "lost"

        # Update the trade in DB
        await self._resolve_trade(
            trade_id=trade["trade_id"],
            outcome=outcome_str,
            pnl=pnl,
            resolved_at=datetime.utcnow().isoformat(),
        )

        logger.info(
            "trade_resolved",
            trade_id=trade["trade_id"],
            market=trade["market_question"][:40],
            side=trade_side,
            entry_price=f"{entry_price:.3f}",
            outcome=outcome_str,
            pnl=f"${pnl:+.2f}",
            edge=f"{trade.get('expected_edge', 0):+.3f}",
        )

        return {
            "trade_id": trade["trade_id"],
            "market_question": trade["market_question"],
            "side": trade_side,
            "size": size,
            "entry_price": entry_price,
            "outcome": outcome_str,
            "pnl": pnl,
            "expected_edge": trade.get("expected_edge", 0),
            "confidence_score": trade.get("confidence_score", 0),
            "paper_trade": trade.get("paper_trade", True),
        }

    @staticmethod
    async def _resolve_trade(
        trade_id: str, outcome: str, pnl: float, resolved_at: str
    ) -> None:
        import aiosqlite
        async with aiosqlite.connect(settings.database_path) as conn:
            await conn.execute(
                """UPDATE executed_trades
                   SET outcome = ?, pnl = ?, resolved_at = ?
                   WHERE trade_id = ?""",
                (outcome, pnl, resolved_at, trade_id),
            )
            await conn.commit()

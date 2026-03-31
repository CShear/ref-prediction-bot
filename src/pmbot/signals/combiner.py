"""Signal combiner — merges whale consensus + AI predictions into trading signals."""

import uuid
from datetime import datetime, timedelta

import httpx
import structlog

from pmbot.config import settings
from pmbot.data import database as db
from pmbot.data.models import ConsensusSignal, ProbabilityEstimate, TradingSignal
from pmbot.ai.engine import AIEngine
from pmbot.whale.tracker import WhaleTracker
from pmbot.signals.scorer import ConfidenceScorer
from pmbot.signals.kelly import PositionSizer

logger = structlog.get_logger()


AI_CACHE_TTL_HOURS = 2  # Re-evaluate a market at most every 2 hours

# Filter out short-term crypto price prediction markets — the AI doesn't have
# real-time price data so these are unreliable.
CRYPTO_FILTER_KEYWORDS = [
    "up or down",
    "bitcoin up", "bitcoin down",
    "ethereum up", "ethereum down",
    "solana up", "solana down",
    "xrp up", "xrp down",
    "doge up", "doge down",
    "bnb up", "bnb down",
    "cardano up", "cardano down",
]


def _is_short_term_crypto(question: str) -> bool:
    """Check if a market is a short-term crypto price prediction."""
    q = question.lower()
    return any(kw in q for kw in CRYPTO_FILTER_KEYWORDS)


class SignalCombiner:
    """Combines whale consensus and AI predictions to generate trading signals."""

    def __init__(self, whale_tracker: WhaleTracker, ai_engine: AIEngine):
        self.whale_tracker = whale_tracker
        self.ai_engine = ai_engine
        self.scorer = ConfidenceScorer()
        self.sizer = PositionSizer()
        # Cache: market_id → (timestamp, ProbabilityEstimate)
        self._ai_cache: dict[str, tuple[datetime, ProbabilityEstimate]] = {}
        # Track which markets already have a signal this session (avoid duplicates)
        self._signaled_markets: dict[str, datetime] = {}

    async def generate_signals(self, on_signal=None) -> list[TradingSignal]:
        """Check for consensus signals, run AI, and emit trading signals.

        Args:
            on_signal: Optional async callback called immediately when a signal
                       is generated, so alerts/trades don't wait for the full batch.

        Caps AI evaluations at 10 per cycle to stay within API rate limits.
        """
        consensus_signals = await self.whale_tracker.get_consensus_signals()

        if not consensus_signals:
            return []

        # Filter out crypto first
        filtered = [c for c in consensus_signals if not _is_short_term_crypto(c.market_question)]

        # Sort by whale count (strongest consensus first)
        filtered.sort(key=lambda c: c.whale_count, reverse=True)

        logger.info(
            "evaluating_consensus_signals",
            total=len(consensus_signals),
            after_filter=len(filtered),
        )

        trading_signals: list[TradingSignal] = []
        evaluated = 0
        max_evaluations = 10  # Cap AI calls per cycle

        for consensus in filtered:
            if evaluated >= max_evaluations:
                break

            # Skip markets already signaled this session (permanent, no TTL)
            if consensus.market_id in self._signaled_markets:
                continue

            # Quick check: can we get a price? If not, market is likely
            # closed/resolved — skip without counting toward the AI cap.
            current_price = await self._get_current_price(
                consensus.market_id, consensus.token_id
            )
            if current_price is None:
                continue

            # Skip markets with extreme prices — likely already resolved.
            # A price below 10% or above 90% means the event is essentially
            # decided. Whale trades from earlier create false consensus.
            if current_price < 0.10 or current_price > 0.90:
                logger.info(
                    "skipping_resolved_market",
                    market_id=consensus.market_id[:12],
                    price=f"{current_price:.4f}",
                    question=consensus.market_question[:50],
                )
                continue

            # Skip markets with too few whales — weak consensus is noise.
            if consensus.whale_count < settings.whale_min_count:
                continue

            evaluated += 1
            try:
                signal = await self._evaluate(consensus, current_price)
                if signal:
                    trading_signals.append(signal)
                    self._signaled_markets[consensus.market_id] = datetime.utcnow()
                    # Immediately notify so Telegram alerts don't wait for full batch
                    if on_signal:
                        try:
                            await on_signal(signal)
                        except Exception as e:
                            logger.warning("on_signal_callback_failed", error=str(e))
            except Exception as e:
                logger.warning(
                    "signal_evaluation_failed",
                    market_id=consensus.market_id[:12],
                    error=str(e),
                )

        if trading_signals:
            logger.info("trading_signals_generated", count=len(trading_signals))

        return trading_signals

    def _get_cached_prediction(self, market_id: str) -> ProbabilityEstimate | None:
        """Return cached AI prediction if still fresh, else None."""
        entry = self._ai_cache.get(market_id)
        if entry is None:
            return None
        cached_at, estimate = entry
        if datetime.utcnow() - cached_at > timedelta(hours=AI_CACHE_TTL_HOURS):
            del self._ai_cache[market_id]
            return None
        return estimate

    def _cache_prediction(
        self, market_id: str, estimate: ProbabilityEstimate
    ) -> None:
        self._ai_cache[market_id] = (datetime.utcnow(), estimate)

    async def _evaluate(
        self, consensus: ConsensusSignal, current_price: float
    ) -> TradingSignal | None:
        """Evaluate a single consensus signal against AI prediction."""
        # Skip markets that already have any trade — open or resolved (DB-level dedup).
        # This also handles bot restarts which clear the in-memory cache.
        if await db.has_any_trade_for_market(consensus.market_id):
            logger.debug(
                "skipping_already_traded",
                market_id=consensus.market_id[:12],
                question=consensus.market_question[:50],
            )
            # Backfill session cache so we skip faster next time
            self._signaled_markets[consensus.market_id] = datetime.utcnow()
            return None

        # Get market details from Gamma — try slug first (works for negrisk),
        # then fall back to condition_id
        question, description, slug, game_start_time = await self._get_market_details(consensus)
        if not question:
            question = consensus.market_question

        # Skip markets where the game/event has already started — the AI
        # doesn't have live game data so its probability estimate is stale.
        if game_start_time:
            try:
                # gameStartTime format: "2026-02-12 03:00:00+00"
                gst = datetime.fromisoformat(game_start_time.replace("+00", "+00:00"))
                if datetime.now(gst.tzinfo) >= gst:
                    logger.info(
                        "skipping_started_game",
                        market_id=consensus.market_id[:12],
                        game_start=game_start_time,
                        question=question[:50],
                    )
                    return None
            except (ValueError, TypeError):
                pass  # Non-standard format, skip the check

        # Check AI cache — skip expensive API calls if we evaluated recently
        ai_estimate = self._get_cached_prediction(consensus.market_id)

        if ai_estimate is None:
            # Build whale activity summary for the prompt
            whale_activity = (
                f"{consensus.whale_count} of {consensus.total_whales_in_market} tracked whales "
                f"are on {consensus.direction} ({consensus.consensus_pct:.0%} consensus). "
                f"Total volume: ${consensus.total_volume:,.0f}. "
                f"Average entry price: {consensus.avg_entry_price:.3f}."
            )

            # Run AI prediction (3 Claude Haiku calls)
            ai_estimate = await self.ai_engine.estimate_probability(
                market_id=consensus.market_id,
                market_question=question,
                market_description=description,
                current_price=current_price,
                whale_activity=whale_activity,
            )
            self._cache_prediction(consensus.market_id, ai_estimate)

            # Store game_start_time on the prediction row for later analysis
            if game_start_time:
                try:
                    await db.update_prediction_game_start(
                        consensus.market_id, game_start_time
                    )
                except Exception as e:
                    logger.warning(
                        "game_start_update_failed",
                        market_id=consensus.market_id[:12],
                        error=str(e),
                    )
        else:
            logger.debug("ai_cache_hit", market_id=consensus.market_id[:12])

        # Check if criteria are met
        if not self._meets_criteria(consensus, ai_estimate):
            return None

        # Determine recommended side
        # AI thinks probability is higher than market → buy YES
        # AI thinks probability is lower than market → buy NO
        if ai_estimate.divergence > 0:
            ai_direction = "YES"
        else:
            ai_direction = "NO"

        # Both must agree on direction
        if ai_direction != consensus.direction:
            logger.debug(
                "direction_mismatch",
                market_id=consensus.market_id[:12],
                whale=consensus.direction,
                ai=ai_direction,
            )
            return None

        recommended_side = consensus.direction

        # Get market liquidity for scoring
        liquidity = await self._get_market_liquidity(consensus.market_id)

        # Score
        confidence = self.scorer.score(
            whale_consensus_pct=consensus.consensus_pct,
            whale_count=consensus.whale_count,
            ai_divergence_pct=ai_estimate.divergence_pct,
            ai_confidence=ai_estimate.confidence,
            market_liquidity=liquidity,
        )

        if confidence < settings.signal_min_confidence:
            return None

        # Size
        edge = abs(ai_estimate.divergence)
        suggested_size = self.sizer.calculate(edge=edge, confidence_score=confidence)

        signal_id = str(uuid.uuid4())[:12]
        now = datetime.utcnow()

        signal = TradingSignal(
            signal_id=signal_id,
            market_id=consensus.market_id,
            market_question=question,
            market_slug=slug,
            token_id=consensus.token_id,
            current_price=current_price,
            recommended_side=recommended_side,
            ai_probability=ai_estimate.estimated_probability,
            ai_reasoning=ai_estimate.reasoning,
            ai_confidence=ai_estimate.confidence,
            whale_consensus_pct=consensus.consensus_pct,
            whale_count=consensus.whale_count,
            whale_wallets=consensus.whale_wallets[:5],  # Limit for display
            confidence_score=confidence,
            suggested_position_size=suggested_size,
            expected_edge=ai_estimate.divergence,
            created_at=now,
            expires_at=now + timedelta(minutes=settings.signal_timeout_minutes),
        )

        # Persist
        await db.insert_trading_signal(
            signal_id=signal.signal_id,
            market_id=signal.market_id,
            market_question=signal.market_question,
            market_slug=signal.market_slug,
            current_price=signal.current_price,
            recommended_side=signal.recommended_side,
            ai_probability=signal.ai_probability,
            ai_reasoning=signal.ai_reasoning,
            ai_confidence=signal.ai_confidence,
            whale_consensus_pct=signal.whale_consensus_pct,
            whale_count=signal.whale_count,
            whale_wallets=",".join(signal.whale_wallets),
            confidence_score=signal.confidence_score,
            suggested_position_size=signal.suggested_position_size,
            expected_edge=signal.expected_edge,
            status=signal.status,
            created_at=signal.created_at.isoformat(),
            expires_at=signal.expires_at.isoformat() if signal.expires_at else "",
            token_id=signal.token_id,
        )

        logger.info(
            "trading_signal",
            signal_id=signal_id,
            market=question[:50],
            side=recommended_side,
            confidence=f"{confidence:.0f}",
            size=f"${suggested_size:.0f}",
            edge=f"{ai_estimate.divergence:+.3f}",
        )

        return signal

    def _meets_criteria(
        self, consensus: ConsensusSignal, ai: ProbabilityEstimate
    ) -> bool:
        """Check if both whale and AI criteria are met."""
        whale_ok = consensus.consensus_pct >= settings.whale_consensus_threshold
        ai_ok = ai.divergence_pct >= (settings.ai_divergence_threshold * 100)
        # Edges above 20% are almost always AI misreading the bet structure
        too_high = abs(ai.divergence) > 0.20
        return whale_ok and ai_ok and not too_high

    async def _get_market_details(
        self, consensus: ConsensusSignal
    ) -> tuple[str, str, str, str | None]:
        """Get market question, description, slug, and gameStartTime from Gamma.

        Tries slug lookup first (works for negrisk/multi-outcome markets),
        then falls back to condition_id lookup.

        Returns (question, description, slug, game_start_time).
        """
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                # Try slug first if we have one from whale trade data
                if consensus.market_slug:
                    resp = await client.get(
                        f"{settings.polymarket_gamma_url}/markets",
                        params={"slug": consensus.market_slug, "limit": 1},
                    )
                    resp.raise_for_status()
                    markets = resp.json()
                    if markets and isinstance(markets, list):
                        m = markets[0]
                        return (
                            m.get("question", ""),
                            m.get("description", ""),
                            m.get("slug", consensus.market_slug),
                            m.get("gameStartTime"),
                        )

                # Fall back to condition_id
                q, d, s = await self.ai_engine.get_market_description(
                    consensus.market_id
                )
                return (q, d, s, None)
        except Exception as e:
            logger.warning(
                "market_details_fetch_failed",
                market_id=consensus.market_id[:12],
                error=str(e),
            )
            return (consensus.market_question, "", consensus.market_slug, None)

    async def _get_current_price(
        self, market_id: str, token_id: str = ""
    ) -> float | None:
        """Get the current price for a market from CLOB.

        If token_id is provided (from whale trade data), use it directly.
        Otherwise look up via Gamma.
        """
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                # Use provided token_id if available
                if token_id:
                    mid_resp = await client.get(
                        f"{settings.polymarket_clob_url}/midpoint",
                        params={"token_id": token_id},
                    )
                    mid_resp.raise_for_status()
                    data = mid_resp.json()
                    mid = data.get("mid")
                    if mid is not None:
                        return float(mid)

                # Fall back to Gamma lookup for token_id
                resp = await client.get(
                    f"{settings.polymarket_gamma_url}/markets",
                    params={"condition_id": market_id, "limit": 1},
                )
                resp.raise_for_status()
                markets = resp.json()
                if not markets:
                    return None

                tokens = markets[0].get("tokens", [])
                yes_token = None
                for t in tokens:
                    if t.get("outcome", "").upper() == "YES":
                        yes_token = t
                        break

                if not yes_token:
                    # For negrisk, take first token
                    if tokens:
                        yes_token = tokens[0]
                    else:
                        return None

                tid = yes_token.get("token_id")
                if tid:
                    mid_resp = await client.get(
                        f"{settings.polymarket_clob_url}/midpoint",
                        params={"token_id": tid},
                    )
                    mid_resp.raise_for_status()
                    data = mid_resp.json()
                    mid = data.get("mid")
                    if mid is not None:
                        return float(mid)

                # Fallback to Gamma price
                return float(yes_token.get("price", 0.5))
        except Exception as e:
            logger.warning("price_fetch_failed", market_id=market_id[:12], error=str(e))
            return None

    async def _get_market_liquidity(self, market_id: str) -> float:
        """Get market liquidity from Gamma."""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{settings.polymarket_gamma_url}/markets",
                    params={"condition_id": market_id, "limit": 1},
                )
                resp.raise_for_status()
                markets = resp.json()
                if markets:
                    return float(markets[0].get("liquidity", 0) or 0)
        except Exception:
            pass
        return 0.0

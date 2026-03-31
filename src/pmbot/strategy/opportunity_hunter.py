"""Phase 0 Track B: Opportunity Hunter.

This module looks for meta-opportunities beyond traditional arbitrage:
- Bot behavior patterns
- New market inefficiencies
- Time-of-day patterns
- Volume tier analysis
- Price movement patterns

Testing the hypotheses from the architecture doc.
"""

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable
import statistics

import structlog

from pmbot.data.models import (
    Market,
    NegRiskEvent,
    OpportunityType,
    PriceMovement,
    TradePattern,
)
from pmbot.data.polymarket import PolymarketCollector

logger = structlog.get_logger()


@dataclass
class MarketSnapshot:
    """Point-in-time snapshot of market state."""
    market_id: str
    timestamp: datetime
    yes_price: float | None
    no_price: float | None
    yes_bid_depth: float
    yes_ask_depth: float
    no_bid_depth: float
    no_ask_depth: float
    volume_24h: float
    spread: float  # YES + NO - 1


@dataclass
class HypothesisResult:
    """Result of testing a hypothesis."""
    hypothesis_name: str
    description: str
    data_points: int
    support_evidence: list[str]
    counter_evidence: list[str]
    conclusion: str  # "supported", "rejected", "inconclusive"
    confidence: float  # 0-1
    recommended_action: str | None = None


@dataclass
class TimeOfDayStats:
    """Statistics by hour of day."""
    hour: int
    opportunities_count: int = 0
    avg_spread: float = 0.0
    avg_depth: float = 0.0
    actionable_count: int = 0


@dataclass
class VolumeTierStats:
    """Statistics by volume tier."""
    tier: str  # "low", "medium", "high"
    min_volume: float
    max_volume: float
    market_count: int = 0
    avg_spread: float = 0.0
    avg_spread_duration_seconds: float = 0.0
    opportunities_count: int = 0


@dataclass
class NewMarketStats:
    """Statistics for newly launched markets."""
    market_id: str
    created_at: datetime
    hours_since_launch: float
    initial_spread: float
    current_spread: float
    spread_change: float
    initial_depth: float
    current_depth: float


class OpportunityHunter:
    """
    Hunts for meta-opportunities beyond traditional arbitrage.

    Tests hypotheses from the architecture document:
    1. Bot rebalancing creates predictable waves
    2. New markets are mispriced for 24-48 hours
    3. Low-volume markets have persistent spreads
    4. News events create predictable bot behavior
    5. Weekend/off-hours have less competition
    6. Complex resolution markets are underpriced
    """

    def __init__(self):
        # Historical data storage
        self.market_snapshots: dict[str, list[MarketSnapshot]] = defaultdict(list)
        self.new_markets: list[NewMarketStats] = []
        self.price_movements: list[PriceMovement] = []
        self.detected_bot_patterns: list[TradePattern] = []

        # Stats by dimension
        self.time_of_day_stats: dict[int, TimeOfDayStats] = {
            h: TimeOfDayStats(hour=h) for h in range(24)
        }
        self.volume_tier_stats: dict[str, VolumeTierStats] = {
            "low": VolumeTierStats(tier="low", min_volume=0, max_volume=1000),
            "medium": VolumeTierStats(tier="medium", min_volume=1000, max_volume=10000),
            "high": VolumeTierStats(tier="high", min_volume=10000, max_volume=float("inf")),
        }

        # For tracking
        self._known_markets: set[str] = set()
        self._running = False

    def _get_volume_tier(self, volume: float) -> str:
        """Categorize market by 24h volume."""
        if volume < 1000:
            return "low"
        elif volume < 10000:
            return "medium"
        else:
            return "high"

    def record_market_snapshot(self, market: Market) -> None:
        """Record a market snapshot for historical analysis."""
        snapshot = MarketSnapshot(
            market_id=market.market_id,
            timestamp=datetime.utcnow(),
            yes_price=market.yes_price,
            no_price=market.no_price,
            yes_bid_depth=market.tokens[0].bid_depth if market.tokens else 0,
            yes_ask_depth=market.tokens[0].ask_depth if market.tokens else 0,
            no_bid_depth=market.tokens[1].bid_depth if len(market.tokens) > 1 else 0,
            no_ask_depth=market.tokens[1].ask_depth if len(market.tokens) > 1 else 0,
            volume_24h=market.volume_24h,
            spread=market.spread_from_unity,
        )

        self.market_snapshots[market.market_id].append(snapshot)

        # Keep only last 24 hours of data per market
        cutoff = datetime.utcnow() - timedelta(hours=24)
        self.market_snapshots[market.market_id] = [
            s for s in self.market_snapshots[market.market_id]
            if s.timestamp > cutoff
        ]

        # Track time of day stats
        hour = snapshot.timestamp.hour
        self.time_of_day_stats[hour].opportunities_count += 1 if snapshot.spread > 0.01 else 0

        # Track volume tier stats
        tier = self._get_volume_tier(market.volume_24h)
        self.volume_tier_stats[tier].market_count += 1

    def detect_new_market(self, market: Market) -> NewMarketStats | None:
        """Check if market is newly launched and track it."""
        if market.market_id in self._known_markets:
            return None

        self._known_markets.add(market.market_id)

        if market.created_at is None:
            return None

        hours_since_launch = (datetime.utcnow() - market.created_at).total_seconds() / 3600

        # Only interested in markets < 48 hours old
        if hours_since_launch > 48:
            return None

        stats = NewMarketStats(
            market_id=market.market_id,
            created_at=market.created_at,
            hours_since_launch=hours_since_launch,
            initial_spread=market.spread_from_unity,
            current_spread=market.spread_from_unity,
            spread_change=0.0,
            initial_depth=market.min_depth,
            current_depth=market.min_depth,
        )

        self.new_markets.append(stats)

        logger.info(
            "new_market_detected",
            market_id=market.market_id,
            hours_old=f"{hours_since_launch:.1f}",
            spread=f"{market.spread_from_unity:.2%}",
            question=market.question[:50],
        )

        return stats

    def detect_price_movement(self, market_id: str) -> PriceMovement | None:
        """Detect significant price movements in a market."""
        snapshots = self.market_snapshots.get(market_id, [])

        if len(snapshots) < 2:
            return None

        # Look for >5% move in last 5 minutes
        recent = [s for s in snapshots if s.timestamp > datetime.utcnow() - timedelta(minutes=5)]

        if len(recent) < 2:
            return None

        first = recent[0]
        last = recent[-1]

        if first.yes_price is None or last.yes_price is None:
            return None

        change = last.yes_price - first.yes_price
        change_pct = abs(change) / first.yes_price if first.yes_price > 0 else 0

        if change_pct < 0.05:  # Less than 5% move
            return None

        movement = PriceMovement(
            market_id=market_id,
            direction="up" if change > 0 else "down",
            start_price=first.yes_price,
            end_price=last.yes_price,
            change_pct=change_pct,
            started_at=first.timestamp,
            ended_at=last.timestamp,
            duration_seconds=(last.timestamp - first.timestamp).total_seconds(),
            volume_during=0,  # Would need trade data
            trades_during=0,
        )

        self.price_movements.append(movement)

        logger.info(
            "price_movement_detected",
            market_id=market_id,
            direction=movement.direction,
            change_pct=f"{change_pct:.1%}",
            duration_seconds=movement.duration_seconds,
        )

        return movement

    def detect_spread_persistence(self, market_id: str) -> tuple[float, float] | None:
        """
        Analyze how long spreads persist in a market.

        Returns (avg_duration_seconds, max_duration_seconds) for spreads > 1%
        """
        snapshots = self.market_snapshots.get(market_id, [])

        if len(snapshots) < 10:
            return None

        # Find continuous periods where spread > 1%
        durations = []
        current_start = None

        for snap in snapshots:
            if snap.spread > 0.01:
                if current_start is None:
                    current_start = snap.timestamp
            else:
                if current_start is not None:
                    duration = (snap.timestamp - current_start).total_seconds()
                    durations.append(duration)
                    current_start = None

        if not durations:
            return None

        return (statistics.mean(durations), max(durations))

    def analyze_bot_patterns(self, market_id: str) -> TradePattern | None:
        """
        Look for bot-like trading patterns.

        Bot indicators:
        - Very consistent trade sizes
        - Regular timing intervals
        - High frequency
        """
        snapshots = self.market_snapshots.get(market_id, [])

        if len(snapshots) < 20:
            return None

        # Analyze depth changes (proxy for trades)
        depth_changes = []
        for i in range(1, len(snapshots)):
            prev = snapshots[i - 1]
            curr = snapshots[i]

            # Total depth change
            prev_depth = prev.yes_bid_depth + prev.yes_ask_depth
            curr_depth = curr.yes_bid_depth + curr.yes_ask_depth
            change = abs(curr_depth - prev_depth)

            if change > 10:  # Significant change
                depth_changes.append({
                    "change": change,
                    "timestamp": curr.timestamp,
                    "interval": (curr.timestamp - prev.timestamp).total_seconds(),
                })

        if len(depth_changes) < 5:
            return None

        # Check for consistency
        changes = [d["change"] for d in depth_changes]
        intervals = [d["interval"] for d in depth_changes if d["interval"] > 0]

        if not intervals:
            return None

        # Coefficient of variation (lower = more consistent)
        change_cv = statistics.stdev(changes) / statistics.mean(changes) if statistics.mean(changes) > 0 else 1
        interval_cv = statistics.stdev(intervals) / statistics.mean(intervals) if statistics.mean(intervals) > 0 else 1

        # Bot-like if both are very consistent
        size_consistency = max(0, 1 - change_cv)
        timing_consistency = max(0, 1 - interval_cv)

        is_bot_like = size_consistency > 0.7 and timing_consistency > 0.5 and len(depth_changes) > 10

        if not is_bot_like:
            return None

        pattern = TradePattern(
            pattern_id=f"{market_id}_{datetime.utcnow().isoformat()}",
            market_id=market_id,
            trade_count=len(depth_changes),
            avg_trade_size=statistics.mean(changes),
            trade_frequency_per_minute=len(depth_changes) / (sum(intervals) / 60) if sum(intervals) > 0 else 0,
            size_consistency=size_consistency,
            timing_consistency=timing_consistency,
            is_bot_like=True,
            confidence=min(size_consistency, timing_consistency),
            detected_at=datetime.utcnow(),
        )

        self.detected_bot_patterns.append(pattern)

        logger.info(
            "bot_pattern_detected",
            market_id=market_id,
            trade_count=pattern.trade_count,
            size_consistency=f"{size_consistency:.2f}",
            timing_consistency=f"{timing_consistency:.2f}",
        )

        return pattern

    async def scan_for_opportunities(self, collector: PolymarketCollector) -> None:
        """Run a single scan looking for meta-opportunities."""
        logger.info("opportunity_hunt_starting")

        async for market in collector.scan_all_markets():
            # Record snapshot
            self.record_market_snapshot(market)

            # Check for new market
            self.detect_new_market(market)

            # Check for price movements
            self.detect_price_movement(market.market_id)

            # Check for bot patterns
            self.analyze_bot_patterns(market.market_id)

        logger.info(
            "opportunity_hunt_complete",
            markets_tracked=len(self.market_snapshots),
            new_markets_found=len(self.new_markets),
            price_movements=len(self.price_movements),
            bot_patterns=len(self.detected_bot_patterns),
        )

    def test_hypothesis_new_markets(self) -> HypothesisResult:
        """
        Hypothesis 2: New markets are mispriced for 24-48 hours.

        Test: Compare initial spreads to spreads after 24+ hours.
        """
        support = []
        counter = []

        # Filter markets that are now >24 hours old
        mature_new_markets = [
            m for m in self.new_markets
            if m.hours_since_launch > 24 and m.hours_since_launch < 72
        ]

        if len(mature_new_markets) < 5:
            return HypothesisResult(
                hypothesis_name="new_market_mispricing",
                description="New markets are mispriced for 24-48 hours",
                data_points=len(mature_new_markets),
                support_evidence=["Insufficient data"],
                counter_evidence=[],
                conclusion="inconclusive",
                confidence=0.0,
            )

        # Compare initial vs current spread
        improvements = []
        for market in mature_new_markets:
            spread_improvement = market.initial_spread - market.current_spread
            improvements.append(spread_improvement)

            if spread_improvement > 0.01:  # Spread tightened by >1%
                support.append(f"Market {market.market_id[:8]}: spread tightened {spread_improvement:.2%}")
            elif spread_improvement < -0.01:  # Spread widened
                counter.append(f"Market {market.market_id[:8]}: spread widened {-spread_improvement:.2%}")

        avg_improvement = statistics.mean(improvements) if improvements else 0

        if avg_improvement > 0.005:
            conclusion = "supported"
            action = "Build alert system for new market launches; trade within first 24 hours"
        elif avg_improvement < -0.005:
            conclusion = "rejected"
            action = None
        else:
            conclusion = "inconclusive"
            action = "Collect more data"

        return HypothesisResult(
            hypothesis_name="new_market_mispricing",
            description="New markets are mispriced for 24-48 hours",
            data_points=len(mature_new_markets),
            support_evidence=support,
            counter_evidence=counter,
            conclusion=conclusion,
            confidence=min(len(mature_new_markets) / 20, 1.0),
            recommended_action=action,
        )

    def test_hypothesis_time_of_day(self) -> HypothesisResult:
        """
        Hypothesis 5: Weekend/off-hours have less competition.

        Test: Compare opportunity rates by hour of day.
        """
        support = []
        counter = []

        # Group by "peak" (8am-8pm UTC) vs "off-peak"
        peak_hours = range(8, 20)
        peak_opps = sum(self.time_of_day_stats[h].opportunities_count for h in peak_hours)
        offpeak_opps = sum(self.time_of_day_stats[h].opportunities_count for h in range(24) if h not in peak_hours)

        peak_count = len(peak_hours)
        offpeak_count = 24 - peak_count

        peak_rate = peak_opps / peak_count if peak_count > 0 else 0
        offpeak_rate = offpeak_opps / offpeak_count if offpeak_count > 0 else 0

        total_opps = peak_opps + offpeak_opps

        if total_opps < 50:
            return HypothesisResult(
                hypothesis_name="time_of_day_opportunity",
                description="Off-peak hours have more opportunities",
                data_points=total_opps,
                support_evidence=["Insufficient data"],
                counter_evidence=[],
                conclusion="inconclusive",
                confidence=0.0,
            )

        if offpeak_rate > peak_rate * 1.2:  # 20% more opportunities off-peak
            support.append(f"Off-peak rate {offpeak_rate:.1f}/hr vs peak {peak_rate:.1f}/hr")
            conclusion = "supported"
            action = "Focus trading on off-peak hours (UTC 8pm-8am)"
        elif peak_rate > offpeak_rate * 1.2:
            counter.append(f"Peak rate {peak_rate:.1f}/hr vs off-peak {offpeak_rate:.1f}/hr")
            conclusion = "rejected"
            action = None
        else:
            conclusion = "inconclusive"
            action = "No significant time-of-day effect detected"

        return HypothesisResult(
            hypothesis_name="time_of_day_opportunity",
            description="Off-peak hours have more opportunities",
            data_points=total_opps,
            support_evidence=support,
            counter_evidence=counter,
            conclusion=conclusion,
            confidence=min(total_opps / 200, 1.0),
            recommended_action=action,
        )

    def test_hypothesis_volume_tiers(self) -> HypothesisResult:
        """
        Hypothesis 3: Low-volume markets have persistent spreads.

        Test: Compare spread persistence across volume tiers.
        """
        support = []
        counter = []

        # Analyze spread persistence by volume tier
        tier_persistence: dict[str, list[float]] = defaultdict(list)

        for market_id, snapshots in self.market_snapshots.items():
            if not snapshots:
                continue

            avg_volume = statistics.mean(s.volume_24h for s in snapshots)
            tier = self._get_volume_tier(avg_volume)

            persistence = self.detect_spread_persistence(market_id)
            if persistence:
                avg_duration, _ = persistence
                tier_persistence[tier].append(avg_duration)

        # Compare tiers
        results = {}
        for tier in ["low", "medium", "high"]:
            durations = tier_persistence.get(tier, [])
            if durations:
                results[tier] = statistics.mean(durations)

        if len(results) < 2:
            return HypothesisResult(
                hypothesis_name="volume_tier_persistence",
                description="Low-volume markets have persistent spreads",
                data_points=sum(len(d) for d in tier_persistence.values()),
                support_evidence=["Insufficient data"],
                counter_evidence=[],
                conclusion="inconclusive",
                confidence=0.0,
            )

        low_avg = results.get("low", 0)
        high_avg = results.get("high", 0)

        if low_avg > high_avg * 2:  # Low volume spreads persist 2x longer
            support.append(f"Low volume persistence {low_avg:.0f}s vs high {high_avg:.0f}s")
            conclusion = "supported"
            action = "Focus on low-volume markets where speed matters less"
        elif high_avg > low_avg:
            counter.append(f"High volume persistence {high_avg:.0f}s vs low {low_avg:.0f}s")
            conclusion = "rejected"
            action = None
        else:
            conclusion = "inconclusive"
            action = "Collect more data"

        return HypothesisResult(
            hypothesis_name="volume_tier_persistence",
            description="Low-volume markets have persistent spreads",
            data_points=sum(len(d) for d in tier_persistence.values()),
            support_evidence=support,
            counter_evidence=counter,
            conclusion=conclusion,
            confidence=0.5,
            recommended_action=action,
        )

    def test_hypothesis_bot_rebalancing(self) -> HypothesisResult:
        """
        Hypothesis 1: Bot rebalancing creates predictable waves.

        Test: After large price moves, is there a predictable reversion?
        """
        support = []
        counter = []

        # Analyze movements for reversion
        reversions = []
        for movement in self.price_movements:
            # Check for reversion after the movement
            market_snapshots = self.market_snapshots.get(movement.market_id, [])

            # Find snapshots after the movement
            after_movement = [
                s for s in market_snapshots
                if s.timestamp > movement.ended_at
                and s.timestamp < movement.ended_at + timedelta(minutes=5)
            ]

            if len(after_movement) < 2 or after_movement[-1].yes_price is None:
                continue

            # Did price revert?
            final_price = after_movement[-1].yes_price
            if movement.direction == "up":
                reversion = movement.end_price - final_price
            else:
                reversion = final_price - movement.end_price

            reversion_pct = reversion / movement.change_pct if movement.change_pct > 0 else 0
            reversions.append(reversion_pct)

            if reversion_pct > 0.3:  # >30% reversion
                support.append(f"Movement in {movement.market_id[:8]} showed {reversion_pct:.0%} reversion")
                movement.reversion_observed = True
                movement.reversion_pct = reversion_pct

        if len(reversions) < 10:
            return HypothesisResult(
                hypothesis_name="bot_rebalancing_waves",
                description="Bot rebalancing creates predictable overshoots",
                data_points=len(reversions),
                support_evidence=["Insufficient data"],
                counter_evidence=[],
                conclusion="inconclusive",
                confidence=0.0,
            )

        avg_reversion = statistics.mean(reversions)

        if avg_reversion > 0.3:
            conclusion = "supported"
            action = "Fade large price movements expecting reversion"
        elif avg_reversion < 0.1:
            conclusion = "rejected"
            action = None
        else:
            conclusion = "inconclusive"
            action = "Collect more data"

        return HypothesisResult(
            hypothesis_name="bot_rebalancing_waves",
            description="Bot rebalancing creates predictable overshoots",
            data_points=len(reversions),
            support_evidence=support,
            counter_evidence=counter,
            conclusion=conclusion,
            confidence=min(len(reversions) / 50, 1.0),
            recommended_action=action,
        )

    def get_hypothesis_report(self) -> dict:
        """Generate report on all hypothesis tests."""
        results = [
            self.test_hypothesis_new_markets(),
            self.test_hypothesis_time_of_day(),
            self.test_hypothesis_volume_tiers(),
            self.test_hypothesis_bot_rebalancing(),
        ]

        return {
            "hypotheses": [
                {
                    "name": r.hypothesis_name,
                    "description": r.description,
                    "conclusion": r.conclusion,
                    "confidence": r.confidence,
                    "data_points": r.data_points,
                    "recommended_action": r.recommended_action,
                }
                for r in results
            ],
            "summary": {
                "supported": sum(1 for r in results if r.conclusion == "supported"),
                "rejected": sum(1 for r in results if r.conclusion == "rejected"),
                "inconclusive": sum(1 for r in results if r.conclusion == "inconclusive"),
            },
            "meta_data": {
                "markets_tracked": len(self.market_snapshots),
                "new_markets_found": len(self.new_markets),
                "price_movements_detected": len(self.price_movements),
                "bot_patterns_detected": len(self.detected_bot_patterns),
            },
        }

    async def run(
        self,
        collector: PolymarketCollector,
        scan_interval_seconds: int = 60,
        report_interval_seconds: int = 3600,
    ) -> None:
        """Run continuous opportunity hunting."""
        self._running = True
        last_report = datetime.utcnow()

        while self._running:
            try:
                await self.scan_for_opportunities(collector)

                # Periodic report
                if (datetime.utcnow() - last_report).total_seconds() >= report_interval_seconds:
                    report = self.get_hypothesis_report()
                    logger.info("hypothesis_report", **report)
                    last_report = datetime.utcnow()

                await asyncio.sleep(scan_interval_seconds)

            except Exception as e:
                logger.error("opportunity_hunt_error", error=str(e))
                await asyncio.sleep(10)

    def stop(self) -> None:
        """Stop the hunter."""
        self._running = False

"""Phase 0: Opportunity logging without trading.

This module detects and logs potential trading opportunities for analysis.
It does NOT execute trades - it only collects data to validate our assumptions.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable
import uuid

import structlog

from pmbot.config import settings
from pmbot.data.models import (
    Market,
    MarketType,
    NegRiskEvent,
    Opportunity,
    OpportunityType,
)
from pmbot.data.polymarket import PolymarketCollector

logger = structlog.get_logger()


# Fee model constants (from architecture doc)
TAKER_FEE_PCT = 0.01          # ~1% taker fee
WINNER_FEE_PCT = 0.02         # 2% winner fee
GAS_COST_USD = 0.10           # ~$0.10 per transaction
MIN_PROFIT_USD = 2.00         # Minimum profit target


@dataclass
class OpportunityStats:
    """Aggregated statistics for a scanning session."""
    session_start: datetime = field(default_factory=datetime.utcnow)
    markets_scanned: int = 0
    negrisk_events_scanned: int = 0

    # Single condition opportunities
    single_cond_opportunities: int = 0
    single_cond_actionable: int = 0  # Meeting our thresholds
    single_cond_total_spread: float = 0.0
    single_cond_max_spread: float = 0.0

    # NegRisk opportunities
    negrisk_opportunities: int = 0
    negrisk_actionable: int = 0
    negrisk_total_spread: float = 0.0
    negrisk_max_spread: float = 0.0

    # By spread bucket
    spreads_under_1pct: int = 0
    spreads_1_to_2pct: int = 0
    spreads_2_to_3pct: int = 0
    spreads_over_3pct: int = 0

    def update_spread_bucket(self, spread_pct: float) -> None:
        """Categorize spread into buckets."""
        if spread_pct < 0.01:
            self.spreads_under_1pct += 1
        elif spread_pct < 0.02:
            self.spreads_1_to_2pct += 1
        elif spread_pct < 0.03:
            self.spreads_2_to_3pct += 1
        else:
            self.spreads_over_3pct += 1


def calculate_break_even_spread(position_size: float) -> float:
    """
    Calculate minimum spread needed to break even.

    Based on architecture doc fee model:
    - Trading fees: ~1% round trip
    - Gas: ~$0.10 per transaction (2 transactions for arb)
    - Winner fee: 2% on winning side
    - Target profit: $2 minimum
    """
    trading_fees = position_size * TAKER_FEE_PCT
    gas_fees = GAS_COST_USD * 2  # Two transactions
    winner_fee = (position_size / 2) * WINNER_FEE_PCT  # On winning half

    total_costs = trading_fees + gas_fees + winner_fee + MIN_PROFIT_USD
    return total_costs / position_size


def assess_single_condition_opportunity(market: Market) -> Opportunity | None:
    """
    Check if a binary market has single-condition arbitrage opportunity.

    Opportunity exists when: YES_price + NO_price < 1.00 (or > 1.00)
    We focus on < 1.00 (buying both sides guarantees $1 at resolution).
    """
    if market.market_type != MarketType.BINARY:
        return None

    yes_price = market.yes_price
    no_price = market.no_price

    if yes_price is None or no_price is None:
        return None

    price_sum = yes_price + no_price
    spread = 1.0 - price_sum  # Positive if underpriced (opportunity)
    spread_pct = abs(spread)

    # Only interested in underpriced markets (YES + NO < 1)
    if spread <= 0:
        return None

    # Minimum spread threshold for logging (1% to capture data)
    if spread_pct < settings.phase0_min_spread_threshold:
        return None

    # Calculate potential profit
    depth = market.min_depth
    position_size = min(depth, 500)  # Cap at $500 for analysis

    # Estimated profit = spread * position - costs
    gross_profit = spread * position_size
    costs = (position_size * TAKER_FEE_PCT) + (GAS_COST_USD * 2) + (position_size / 2 * WINNER_FEE_PCT)
    estimated_profit = gross_profit - costs

    # Is this actionable?
    break_even = calculate_break_even_spread(position_size)
    is_actionable = spread_pct >= break_even and depth >= 100 and estimated_profit >= MIN_PROFIT_USD

    rejection_reason = None
    if not is_actionable:
        if spread_pct < break_even:
            rejection_reason = f"Spread {spread_pct:.2%} below break-even {break_even:.2%}"
        elif depth < 100:
            rejection_reason = f"Insufficient depth: ${depth:.2f}"
        elif estimated_profit < MIN_PROFIT_USD:
            rejection_reason = f"Estimated profit ${estimated_profit:.2f} below minimum"

    return Opportunity(
        opportunity_id=str(uuid.uuid4()),
        opportunity_type=OpportunityType.SINGLE_CONDITION_ARB,
        market_id=market.market_id,
        event_id=None,
        spread=spread,
        spread_pct=spread_pct,
        depth_available=depth,
        estimated_profit=estimated_profit,
        estimated_profit_pct=estimated_profit / position_size if position_size > 0 else 0,
        detected_at=datetime.utcnow(),
        last_seen_at=datetime.utcnow(),
        is_actionable=is_actionable,
        rejection_reason=rejection_reason,
        market_snapshot=market,
    )


def assess_negrisk_opportunity(event: NegRiskEvent) -> Opportunity | None:
    """
    Check if a NegRisk event has rebalancing opportunity.

    Opportunity exists when: sum(YES_prices) != 1.00
    """
    if len(event.markets) < 2:
        return None

    price_sum = event.price_sum
    spread = abs(1.0 - price_sum)
    spread_pct = spread

    # Minimum threshold for logging
    if spread_pct < settings.phase0_min_spread_threshold:
        return None

    depth = event.min_depth
    position_size = min(depth, 500)

    # NegRisk profit calculation is more complex
    # Simplified: spread * position - costs
    gross_profit = spread * position_size
    num_legs = len(event.markets)
    costs = (position_size * TAKER_FEE_PCT * num_legs) + (GAS_COST_USD * num_legs)
    estimated_profit = gross_profit - costs

    break_even = calculate_break_even_spread(position_size) * num_legs / 2
    is_actionable = spread_pct >= break_even and depth >= 100 and estimated_profit >= MIN_PROFIT_USD

    rejection_reason = None
    if not is_actionable:
        if spread_pct < break_even:
            rejection_reason = f"Spread {spread_pct:.2%} below break-even {break_even:.2%}"
        elif depth < 100:
            rejection_reason = f"Insufficient depth: ${depth:.2f}"
        elif estimated_profit < MIN_PROFIT_USD:
            rejection_reason = f"Estimated profit ${estimated_profit:.2f} below minimum"

    return Opportunity(
        opportunity_id=str(uuid.uuid4()),
        opportunity_type=OpportunityType.NEGRISK_REBALANCE,
        market_id=event.event_id,
        event_id=event.event_id,
        spread=spread,
        spread_pct=spread_pct,
        depth_available=depth,
        estimated_profit=estimated_profit,
        estimated_profit_pct=estimated_profit / position_size if position_size > 0 else 0,
        detected_at=datetime.utcnow(),
        last_seen_at=datetime.utcnow(),
        is_actionable=is_actionable,
        rejection_reason=rejection_reason,
        event_snapshot=event,
    )


class OpportunityLogger:
    """
    Phase 0 opportunity logger.

    Scans markets, detects opportunities, and logs them for analysis.
    Does NOT execute any trades.
    """

    def __init__(
        self,
        on_opportunity: Callable[[Opportunity], None] | None = None,
    ):
        self.on_opportunity = on_opportunity
        self.stats = OpportunityStats()
        self.opportunities: list[Opportunity] = []
        self._running = False

    def log_opportunity(self, opp: Opportunity) -> None:
        """Log a detected opportunity."""
        self.opportunities.append(opp)

        # Update stats
        self.stats.update_spread_bucket(opp.spread_pct)

        if opp.opportunity_type == OpportunityType.SINGLE_CONDITION_ARB:
            self.stats.single_cond_opportunities += 1
            self.stats.single_cond_total_spread += opp.spread_pct
            self.stats.single_cond_max_spread = max(self.stats.single_cond_max_spread, opp.spread_pct)
            if opp.is_actionable:
                self.stats.single_cond_actionable += 1

        elif opp.opportunity_type == OpportunityType.NEGRISK_REBALANCE:
            self.stats.negrisk_opportunities += 1
            self.stats.negrisk_total_spread += opp.spread_pct
            self.stats.negrisk_max_spread = max(self.stats.negrisk_max_spread, opp.spread_pct)
            if opp.is_actionable:
                self.stats.negrisk_actionable += 1

        # Callback
        if self.on_opportunity:
            self.on_opportunity(opp)

        # Log based on significance
        log_func = logger.info if opp.is_actionable else logger.debug
        log_func(
            "opportunity_detected",
            type=opp.opportunity_type.value,
            spread_pct=f"{opp.spread_pct:.2%}",
            depth=f"${opp.depth_available:.2f}",
            profit=f"${opp.estimated_profit:.2f}",
            actionable=opp.is_actionable,
            rejection=opp.rejection_reason,
        )

    async def scan_once(self, collector: PolymarketCollector) -> None:
        """Perform a single scan of all markets."""
        scan_start = datetime.utcnow()

        # Scan binary markets for single-condition arb
        logger.info("scanning_binary_markets")
        async for market in collector.scan_all_markets():
            self.stats.markets_scanned += 1

            if market.market_type == MarketType.BINARY:
                opp = assess_single_condition_opportunity(market)
                if opp:
                    self.log_opportunity(opp)

        # Scan NegRisk events
        logger.info("scanning_negrisk_events")
        events = collector.get_negrisk_events()

        for event_id in events:
            self.stats.negrisk_events_scanned += 1

            event = await collector.get_negrisk_event_with_books(event_id)
            if event:
                opp = assess_negrisk_opportunity(event)
                if opp:
                    self.log_opportunity(opp)

        scan_duration = (datetime.utcnow() - scan_start).total_seconds()
        logger.info(
            "scan_complete",
            duration_seconds=f"{scan_duration:.1f}",
            markets=self.stats.markets_scanned,
            negrisk_events=self.stats.negrisk_events_scanned,
            single_cond_opps=self.stats.single_cond_opportunities,
            negrisk_opps=self.stats.negrisk_opportunities,
            actionable=self.stats.single_cond_actionable + self.stats.negrisk_actionable,
        )

    async def run(
        self,
        scan_interval_seconds: int = 60,
        refresh_interval_seconds: int = 300,
    ) -> None:
        """
        Run continuous opportunity scanning.

        Args:
            scan_interval_seconds: How often to scan for opportunities
            refresh_interval_seconds: How often to refresh market list
        """
        self._running = True
        last_refresh = datetime.min

        async with PolymarketCollector() as collector:
            while self._running:
                try:
                    # Refresh markets periodically
                    now = datetime.utcnow()
                    if (now - last_refresh).total_seconds() >= refresh_interval_seconds:
                        await collector.refresh_markets()
                        last_refresh = now

                    # Scan for opportunities
                    await self.scan_once(collector)

                    # Wait before next scan
                    await asyncio.sleep(scan_interval_seconds)

                except Exception as e:
                    logger.error("scan_error", error=str(e))
                    await asyncio.sleep(10)  # Back off on error

    def stop(self) -> None:
        """Stop the scanner."""
        self._running = False

    def get_summary(self) -> dict:
        """Get summary statistics."""
        duration = (datetime.utcnow() - self.stats.session_start).total_seconds()
        hours = duration / 3600

        return {
            "session_duration_hours": round(hours, 2),
            "markets_scanned": self.stats.markets_scanned,
            "negrisk_events_scanned": self.stats.negrisk_events_scanned,
            "total_opportunities": len(self.opportunities),
            "single_condition": {
                "total": self.stats.single_cond_opportunities,
                "actionable": self.stats.single_cond_actionable,
                "max_spread": f"{self.stats.single_cond_max_spread:.2%}",
            },
            "negrisk": {
                "total": self.stats.negrisk_opportunities,
                "actionable": self.stats.negrisk_actionable,
                "max_spread": f"{self.stats.negrisk_max_spread:.2%}",
            },
            "spread_distribution": {
                "under_1pct": self.stats.spreads_under_1pct,
                "1_to_2pct": self.stats.spreads_1_to_2pct,
                "2_to_3pct": self.stats.spreads_2_to_3pct,
                "over_3pct": self.stats.spreads_over_3pct,
            },
            "opportunities_per_hour": round(len(self.opportunities) / hours, 2) if hours > 0 else 0,
            "actionable_per_hour": round(
                (self.stats.single_cond_actionable + self.stats.negrisk_actionable) / hours, 2
            ) if hours > 0 else 0,
        }

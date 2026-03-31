"""NegRisk Political Market Scanner.

Focused scanner for true NegRisk markets (mutually exclusive outcomes)
in political categories where arbitrage opportunities are most likely.
"""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx
import structlog

from pmbot.config import settings

logger = structlog.get_logger()

# Fee model
TOTAL_FEE_PCT = 0.025  # ~2.5% all-in (taker + winner + gas)
MIN_LIQUIDITY = 100    # Minimum liquidity to consider a condition


@dataclass
class NegRiskOpportunity:
    """A detected NegRisk arbitrage opportunity."""
    event_id: str
    event_title: str
    n_conditions: int
    total_liquidity: float
    volume_24h: float
    price_sum: float
    spread: float  # 1.0 - price_sum (positive = buy opportunity)
    spread_pct: float
    net_profit_pct: float  # After fees
    strategy: str  # "BUY_ALL_YES" or "SELL_ALL_YES"
    is_profitable: bool
    conditions: list[dict]
    detected_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class ScanResult:
    """Results from a NegRisk scan."""
    scan_time: datetime
    events_scanned: int
    political_events: int
    opportunities_found: int
    profitable_opportunities: int
    opportunities: list[NegRiskOpportunity]

    # Spread distribution
    spread_under_1pct: int = 0
    spread_1_to_2pct: int = 0
    spread_2_to_3pct: int = 0
    spread_over_3pct: int = 0


class NegRiskScanner:
    """
    Scanner for NegRisk political markets.

    Focuses on true NegRisk markets (mutually exclusive outcomes)
    in political categories where research shows most arbitrage exists.
    """

    # Keywords indicating mutually exclusive outcomes (true NegRisk)
    EXCLUSIVE_KEYWORDS = [
        "who will win", "winner", "who will be", "nominate", "nominee",
        "next president", "next prime minister", "next leader", "next chancellor",
        "which party will win", "election winner", "who will become",
        "fed chair", "next governor", "champion", "mvp"
    ]

    # Keywords indicating non-exclusive outcomes (NOT true NegRisk)
    NON_EXCLUSIVE_KEYWORDS = [
        "which states", "which countries", "who will meet", "who will visit",
        "what will", "who will leave", "who will pardon", "who will announce",
        "what will happen", "which cities", "who will", "before"
    ]

    # Political keywords
    POLITICAL_KEYWORDS = [
        "trump", "biden", "election", "president", "congress", "senate",
        "governor", "vote", "republican", "democrat", "gop", "primary",
        "cabinet", "minister", "parliament", "political", "party", "nominee",
        "fed chair", "secretary", "speaker", "scotus", "supreme court",
        "prime minister", "chancellor"
    ]

    def __init__(self, base_url: str = "https://gamma-api.polymarket.com"):
        self.base_url = base_url
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "NegRiskScanner":
        self._client = httpx.AsyncClient(timeout=60.0)
        return self

    async def __aexit__(self, *args) -> None:
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Scanner not initialized. Use async context manager.")
        return self._client

    def _get_yes_price(self, market: dict) -> float | None:
        """Extract YES price from market data."""
        prices = market.get("outcomePrices")
        if prices:
            if isinstance(prices, str):
                try:
                    prices = json.loads(prices)
                except (json.JSONDecodeError, TypeError):
                    pass
            if isinstance(prices, list) and prices:
                try:
                    return float(prices[0])
                except (ValueError, TypeError, IndexError):
                    pass
        return None

    def _is_true_negrisk(self, title: str, markets: list[dict]) -> bool:
        """Check if event represents true NegRisk (mutually exclusive)."""
        title_lower = title.lower()

        # Check for non-exclusive patterns first
        if any(k in title_lower for k in self.NON_EXCLUSIVE_KEYWORDS):
            return False

        # Check for exclusive patterns
        if any(k in title_lower for k in self.EXCLUSIVE_KEYWORDS):
            return True

        # Check market questions for "win" pattern
        for m in markets:
            q = m.get("question", "").lower()
            if "win" in q or "nominee" in q or "next" in q:
                return True

        return False

    def _is_political(self, title: str, markets: list[dict]) -> bool:
        """Check if event is political."""
        all_text = title.lower()
        for m in markets:
            all_text += " " + m.get("question", "").lower()

        return any(k in all_text for k in self.POLITICAL_KEYWORDS)

    async def fetch_events(self, limit: int = 2000) -> list[dict]:
        """Fetch all active events."""
        all_events = []
        offset = 0
        batch_size = 100

        while len(all_events) < limit:
            resp = await self.client.get(
                f"{self.base_url}/events",
                params={
                    "limit": batch_size,
                    "offset": offset,
                    "active": "true",
                    "closed": "false"
                }
            )
            resp.raise_for_status()
            batch = resp.json()

            if not batch:
                break

            all_events.extend(batch)
            offset += batch_size

            # Rate limiting
            await asyncio.sleep(0.1)

        return all_events

    def analyze_event(self, event: dict) -> NegRiskOpportunity | None:
        """Analyze a single event for arbitrage opportunity."""
        title = event.get("title", "")
        markets = event.get("markets", [])

        if len(markets) < 2:
            return None

        # Filter to liquid conditions only
        liquid_conditions = []
        for m in markets:
            liq = float(m.get("liquidity", 0) or 0)
            yes_price = self._get_yes_price(m)

            if liq >= MIN_LIQUIDITY and yes_price is not None:
                liquid_conditions.append({
                    "question": m.get("question", ""),
                    "yes_price": yes_price,
                    "liquidity": liq,
                    "volume_24h": float(m.get("volume24hr", 0) or 0),
                    "condition_id": m.get("conditionId", ""),
                })

        if len(liquid_conditions) < 2:
            return None

        # Calculate totals
        total_liq = sum(c["liquidity"] for c in liquid_conditions)
        total_vol = sum(c["volume_24h"] for c in liquid_conditions)
        price_sum = sum(c["yes_price"] for c in liquid_conditions)

        spread = 1.0 - price_sum  # Positive = underpriced, negative = overpriced
        spread_pct = abs(spread)
        net_profit_pct = spread_pct - TOTAL_FEE_PCT

        # Determine strategy
        if spread > 0:
            strategy = "BUY_ALL_YES"
        else:
            strategy = "SELL_ALL_YES"

        is_profitable = net_profit_pct > 0

        return NegRiskOpportunity(
            event_id=event.get("id", ""),
            event_title=title,
            n_conditions=len(liquid_conditions),
            total_liquidity=total_liq,
            volume_24h=total_vol,
            price_sum=price_sum,
            spread=spread,
            spread_pct=spread_pct,
            net_profit_pct=net_profit_pct,
            strategy=strategy,
            is_profitable=is_profitable,
            conditions=sorted(liquid_conditions, key=lambda x: -x["yes_price"]),
        )

    async def scan(self, political_only: bool = True) -> ScanResult:
        """
        Scan for NegRisk arbitrage opportunities.

        Args:
            political_only: If True, only scan political markets

        Returns:
            ScanResult with all findings
        """
        logger.info("negrisk_scan_starting", political_only=political_only)

        # Fetch all events
        events = await self.fetch_events()
        logger.info("events_fetched", count=len(events))

        opportunities = []
        political_count = 0

        for event in events:
            title = event.get("title", "")
            markets = event.get("markets", [])

            # Filter for true NegRisk
            if not self._is_true_negrisk(title, markets):
                continue

            # Filter for political if requested
            if political_only and not self._is_political(title, markets):
                continue

            political_count += 1

            # Analyze for opportunity
            opp = self.analyze_event(event)
            if opp and opp.spread_pct >= 0.005:  # Log if >0.5% spread
                opportunities.append(opp)

        # Build result
        result = ScanResult(
            scan_time=datetime.utcnow(),
            events_scanned=len(events),
            political_events=political_count,
            opportunities_found=len(opportunities),
            profitable_opportunities=sum(1 for o in opportunities if o.is_profitable),
            opportunities=sorted(opportunities, key=lambda x: -x.spread_pct),
        )

        # Spread distribution
        for opp in opportunities:
            if opp.spread_pct < 0.01:
                result.spread_under_1pct += 1
            elif opp.spread_pct < 0.02:
                result.spread_1_to_2pct += 1
            elif opp.spread_pct < 0.03:
                result.spread_2_to_3pct += 1
            else:
                result.spread_over_3pct += 1

        logger.info(
            "negrisk_scan_complete",
            events_scanned=result.events_scanned,
            political_events=result.political_events,
            opportunities=result.opportunities_found,
            profitable=result.profitable_opportunities,
        )

        return result

    def format_report(self, result: ScanResult) -> str:
        """Format scan results as a readable report."""
        lines = [
            "=" * 70,
            "NEGRISK POLITICAL MARKET SCAN REPORT",
            f"Scan Time: {result.scan_time.isoformat()}",
            "=" * 70,
            "",
            f"Events Scanned: {result.events_scanned}",
            f"Political NegRisk Events: {result.political_events}",
            f"Opportunities Found (>0.5% spread): {result.opportunities_found}",
            f"Profitable Opportunities (>2.5% spread): {result.profitable_opportunities}",
            "",
            "Spread Distribution:",
            f"  <1%:  {result.spread_under_1pct}",
            f"  1-2%: {result.spread_1_to_2pct}",
            f"  2-3%: {result.spread_2_to_3pct}",
            f"  >3%:  {result.spread_over_3pct}",
            "",
        ]

        if result.opportunities:
            lines.append("=" * 70)
            lines.append("TOP OPPORTUNITIES")
            lines.append("=" * 70)

            for opp in result.opportunities[:15]:
                status = "✅ PROFITABLE" if opp.is_profitable else "⚠️  Marginal" if opp.spread_pct > 0.015 else "❌ Not profitable"

                lines.append("")
                lines.append(f"{status}")
                lines.append(f"  {opp.event_title[:60]}...")
                lines.append(f"  Conditions: {opp.n_conditions} | Liquidity: ${opp.total_liquidity:,.0f}")
                lines.append(f"  Sum(YES): {opp.price_sum:.4f} | Spread: {opp.spread:+.2%}")
                lines.append(f"  Strategy: {opp.strategy} | Net Profit: {opp.net_profit_pct:+.2%}")

                if opp.is_profitable:
                    lines.append(f"  Top conditions:")
                    for c in opp.conditions[:5]:
                        q = c["question"][:40]
                        lines.append(f"    YES:{c['yes_price']:.3f} | ${c['liquidity']:>10,.0f} | {q}...")

        return "\n".join(lines)


async def run_scan():
    """Run a quick scan and print results."""
    async with NegRiskScanner() as scanner:
        result = await scanner.scan(political_only=True)
        print(scanner.format_report(result))
        return result


if __name__ == "__main__":
    asyncio.run(run_scan())

"""Detect consensus among whale wallets on market directions."""

from collections import defaultdict
from datetime import datetime

import structlog

from pmbot.config import settings
from pmbot.data import database as db
from pmbot.data.models import ConsensusSignal

logger = structlog.get_logger()


class ConsensusDetector:
    """Detects when a threshold of whale wallets agree on a market direction."""

    async def detect_all_consensus(self) -> list[ConsensusSignal]:
        """Scan recent whale trades and return markets with consensus."""
        trades = await db.get_recent_whale_trades(
            hours_back=settings.whale_trade_lookback_hours
        )

        if not trades:
            return []

        # Group trades by market_id
        by_market: dict[str, list[dict]] = defaultdict(list)
        for t in trades:
            by_market[t["market_id"]].append(t)

        signals = []
        for market_id, market_trades in by_market.items():
            signal = self._check_market_consensus(market_id, market_trades)
            if signal:
                signals.append(signal)

        if signals:
            logger.info("consensus_scan_complete", signals_found=len(signals))
        return signals

    def _check_market_consensus(
        self, market_id: str, trades: list[dict]
    ) -> ConsensusSignal | None:
        """Check if trades for a single market show whale consensus."""
        # Deduplicate by wallet — keep the latest trade per wallet
        latest_by_wallet: dict[str, dict] = {}
        for t in trades:
            wallet = t["wallet_address"]
            existing = latest_by_wallet.get(wallet)
            if existing is None or t["timestamp"] > existing["timestamp"]:
                latest_by_wallet[wallet] = t

        if len(latest_by_wallet) < 2:
            return None

        # Count BUY-YES vs BUY-NO (simplification: side=BUY means they're entering)
        yes_wallets: list[str] = []
        no_wallets: list[str] = []
        yes_volume = 0.0
        no_volume = 0.0
        yes_prices: list[float] = []
        no_prices: list[float] = []

        for wallet, t in latest_by_wallet.items():
            outcome = t["outcome"].upper()
            side = t["side"].upper()

            # For binary markets: outcome is YES/NO
            # For multi-outcome (negrisk) markets: outcome is e.g. "SEAHAWKS"
            # In both cases: BUY means bullish on that outcome, SELL means bearish
            #
            # BUY YES or SELL NO = bullish on YES
            # BUY NO or SELL YES = bullish on NO
            # BUY <other> = bullish on YES (treated as buying an outcome)
            is_yes_side = (
                (side == "BUY" and outcome in ("YES", "Y"))
                or (side == "SELL" and outcome in ("NO", "N"))
                or (side == "BUY" and outcome not in ("NO", "N", "YES", "Y"))
            )

            if is_yes_side:
                yes_wallets.append(wallet)
                yes_volume += float(t.get("size", 0))
                yes_prices.append(float(t.get("price", 0)))
            else:
                no_wallets.append(wallet)
                no_volume += float(t.get("size", 0))
                no_prices.append(float(t.get("price", 0)))

        total_wallets = len(latest_by_wallet)

        # Check YES consensus
        yes_pct = len(yes_wallets) / total_wallets
        no_pct = len(no_wallets) / total_wallets

        threshold = settings.whale_consensus_threshold

        if yes_pct >= threshold:
            direction = "YES"
            whale_wallets = yes_wallets
            whale_count = len(yes_wallets)
            total_vol = yes_volume
            avg_price = sum(yes_prices) / len(yes_prices) if yes_prices else 0
            consensus_pct = yes_pct
        elif no_pct >= threshold:
            direction = "NO"
            whale_wallets = no_wallets
            whale_count = len(no_wallets)
            total_vol = no_volume
            avg_price = sum(no_prices) / len(no_prices) if no_prices else 0
            consensus_pct = no_pct
        else:
            return None

        # Use the question/slug from the first trade
        question = trades[0].get("market_question", market_id)
        slug = trades[0].get("market_slug", "")

        # Pick token_id from a trade on the consensus side (not just first trade,
        # which could be for the opposite outcome)
        token_id = ""
        for wallet in whale_wallets:
            tid = latest_by_wallet[wallet].get("token_id", "")
            if tid:
                token_id = tid
                break

        return ConsensusSignal(
            market_id=market_id,
            market_question=question,
            direction=direction,
            whale_count=whale_count,
            total_whales_in_market=total_wallets,
            consensus_pct=consensus_pct,
            total_volume=total_vol,
            avg_entry_price=avg_price,
            whale_wallets=whale_wallets,
            market_slug=slug,
            token_id=token_id,
        )
